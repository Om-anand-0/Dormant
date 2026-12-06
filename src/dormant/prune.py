"""Find and delete archives nobody can need any more.

Never deletes the only copy of hibernated data while its project still exists: an
ACTIVE archive goes only when its project folder is gone, or (with ``--older``) when
its target folder exists again.
"""

import logging
import os
import time
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from dormant import config, purge
from dormant.detectors import Reinstall
from dormant.errors import RestoreError, UnsafePathError
from dormant.index import ArchiveRecord, ArchiveState, Index

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Candidate:
    """An index record to delete, with why."""

    record: ArchiveRecord
    reason: str


def candidates(index: Index, older: timedelta | None = None) -> list[Candidate]:
    """List records whose archives (or rows) can go.

    Args:
        index: Open archive index.
        older: Also take ACTIVE archives at least this old whose target exists again.

    Returns:
        Candidates, oldest first.
    """
    cutoff = None if older is None else time.time() - older.total_seconds()
    out = []
    for rec in index.all():
        reason = _reason(rec, cutoff)
        if reason:
            out.append(Candidate(rec, reason))
    return out


def _reason(rec: ArchiveRecord, cutoff: float | None) -> str:
    if rec.state == ArchiveState.RESTORED:
        return ""
    if not os.path.isdir(rec.project_root):  # noqa: PTH112
        return "project folder no longer exists"
    if rec.state == ArchiveState.STALE:
        return "target was recreated; archive is stale"
    target_back = os.path.lexists(rec.target)
    old = cutoff is not None and rec.created_at <= cutoff
    if rec.state == ArchiveState.ACTIVE and old and target_back:
        return "older than --older and the target exists again"
    return ""


def remove(rec: ArchiveRecord, *, index: Index) -> int:
    """Delete a record's archive file (if any), then its index row.

    Args:
        rec: The record.
        index: Open archive index.

    Returns:
        Bytes freed in the archive store.

    Raises:
        UnsafePathError: The archive path is not inside the archive store.
        OSError: The file could not be deleted (the row is kept).
    """
    freed = 0
    if rec.archive_path is not None:
        store = Path(os.path.realpath(config.archive_dir()))
        path = Path(os.path.realpath(rec.archive_path))
        if path.parent != store:
            raise UnsafePathError(f"{rec.archive_path} is not in the archive store {store}")
        if path.exists():
            freed = path.stat().st_size
            path.unlink()
    index.delete(rec.id)
    return freed


@dataclass(frozen=True, slots=True)
class Conversion:
    """An ACTIVE archive that can become a reinstall-on-wake record to free store space."""

    record: ArchiveRecord
    reinstall: Reinstall


@dataclass(frozen=True, slots=True)
class StorePlan:
    """What it takes to get the archive store under its limit."""

    limit: int
    total: int  # active archive bytes before any change (minus what ``candidates`` already frees)
    conversions: tuple[Conversion, ...]

    @property
    def freed(self) -> int:
        return sum(c.record.archive_bytes for c in self.conversions)

    @property
    def shortfall(self) -> int:
        """Bytes still over the limit after every planned conversion (0 = limit reachable)."""
        return max(0, self.total - self.freed - self.limit)


def convertible(rec: ArchiveRecord) -> Reinstall | None:
    """Return the reinstall command if dropping ``rec``'s archive is safe, else None.

    Same rule as ``hibernate --purge``: a ``dependencies`` target whose detector lockfile
    exists in the project. Build output and anything without a lockfile never qualifies.
    """
    if rec.state != ArchiveState.ACTIVE or rec.archive_path is None or rec.kind != "dependencies":
        return None
    if not os.path.isdir(rec.project_root):  # noqa: PTH112
        return None
    return purge.reinstall_for(rec.project_root, rec.target.name)


def plan_store_limit(
    index: Index, limit: int, already_freed: frozenset[str] = frozenset()
) -> StorePlan:
    """Pick the oldest convertible archives until the store fits under ``limit``.

    Args:
        index: Open archive index.
        limit: Maximum total active archive bytes.
        already_freed: Record ids a normal prune is deleting anyway (not counted).

    Returns:
        The plan; ``shortfall > 0`` when eligible archives cannot reach the limit.
    """
    active = [
        r for r in index.all() if r.state == ArchiveState.ACTIVE and r.id not in already_freed
    ]
    total = sum(r.archive_bytes for r in active)
    picked: list[Conversion] = []
    for rec in active:  # index.all() is oldest first
        if total - sum(c.record.archive_bytes for c in picked) <= limit:
            break
        cmd = convertible(rec)
        if cmd is not None:
            picked.append(Conversion(rec, cmd))
    return StorePlan(limit, total, tuple(picked))


def convert(conv: Conversion, *, index: Index) -> int:
    """Turn an ACTIVE archive into a PURGED record, then delete the archive file.

    The index is updated durably first, so a crash leaves either the untouched ACTIVE
    record with its archive, or a PURGED record (wake reinstalls) plus at worst an
    orphaned archive file. Never a record pointing at a missing archive.

    Args:
        conv: The planned conversion.
        index: Open archive index.

    Returns:
        Bytes freed in the archive store.

    Raises:
        RestoreError: The lockfile is gone (nothing changed).
        UnsafePathError: The archive is not inside the store (nothing changed).
    """
    rec, cmd = conv.record, conv.reinstall
    assert rec.archive_path is not None  # noqa: S101 - convertible() guarantees it
    if not (rec.project_root / cmd.lockfile).is_file():
        raise RestoreError(f"{cmd.lockfile} is missing; keeping the archive of {rec.target}")
    store = Path(os.path.realpath(config.archive_dir()))
    path = Path(os.path.realpath(rec.archive_path))
    if path.parent != store:
        raise UnsafePathError(f"{rec.archive_path} is not in the archive store {store}")
    index.mark_purged(rec.id, cmd.argv(), cmd.lockfile)
    freed = path.stat().st_size if path.exists() else 0
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:  # record is already valid; the file is just an orphan
        logger.warning("converted %s but could not delete %s: %s", rec.target, path, exc)
        return 0
    return freed
