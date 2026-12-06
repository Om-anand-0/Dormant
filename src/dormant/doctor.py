"""``dormant doctor``: read-only diagnostics to paste into a bug report.

Every check is isolated: a failure becomes the string ``"error: <msg>"``, never an exception.
"""

import os
import subprocess
import sys
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TypeVar

from dormant import __version__, config, update
from dormant import platform as _platform
from dormant.errors import UpdateError
from dormant.index import ArchiveState, Index

_GIT_TIMEOUT = 5
_T = TypeVar("_T")


@dataclass(frozen=True, slots=True)
class Report:
    """Diagnostics; field names are the stable ``--json`` keys."""

    dormant_version: str
    python_version: str
    python_executable: str
    platform: str
    wsl: bool
    install_method: str
    upgrade_command: str | None
    data_dir: str
    data_dir_exists: bool
    data_dir_free_bytes: int | str
    index_path: str
    index_exists: bool
    active_archives: int | str
    archive_bytes: int | str
    symlinks_supported: bool | str
    git_found: bool
    git_version: str | None
    shell: str | None
    # The hooks export nothing a child process can see, so this is always "unknown".
    hook_installed: str

    def as_dict(self) -> dict[str, object]:
        """Return the report as a JSON-ready dict."""
        return asdict(self)


def _safe(fn: Callable[[], _T]) -> _T | str:
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001 - diagnostics must never raise
        return f"error: {exc}"


def _upgrade_command() -> str | None:
    try:
        return " ".join(update.upgrade_command())
    except Exception:  # noqa: BLE001 - unknown is a valid answer
        return None


def _git_version() -> tuple[bool, str | None]:
    try:
        exe = update._tool("git", "--version")
        out = subprocess.run(  # noqa: S603 - fixed argv, no shell
            exe, capture_output=True, text=True, timeout=_GIT_TIMEOUT, check=False
        ).stdout.strip()
    except Exception as exc:  # noqa: BLE001
        found = not isinstance(exc, UpdateError)
        return found, None if not found else f"error: {exc}"
    return True, out or None


def _index_stats(path: Path) -> tuple[int | str, int | str]:
    if not path.is_file():
        return 0, 0
    try:
        with Index(path) as index:
            active = [r for r in index.all() if r.state is ArchiveState.ACTIVE]
    except Exception as exc:  # noqa: BLE001
        return f"error: {exc}", f"error: {exc}"
    return len(active), sum(r.archive_bytes for r in active)


def _symlinks(data: Path) -> bool:
    # Probe the data dir if it exists, else the temp dir; never create anything.
    import tempfile

    return _platform.symlinks_supported(data if data.is_dir() else Path(tempfile.gettempdir()))


def gather() -> Report:
    """Collect diagnostics without modifying anything.

    Returns:
        The report; failed checks hold ``"error: ..."`` strings.
    """
    data = config.data_path()
    index_file = data / "index.sqlite3"
    git_found, git_version = _git_version()
    active, size = _index_stats(index_file)
    return Report(
        dormant_version=__version__,
        python_version=sys.version.split()[0],
        python_executable=sys.executable,
        platform=_safe(lambda: __import__("platform").platform()),
        wsl=_platform.is_wsl(),
        install_method=_safe(update.install_method),
        upgrade_command=_upgrade_command(),
        data_dir=str(data),
        data_dir_exists=data.is_dir(),
        data_dir_free_bytes=_safe(lambda: _platform.free_bytes(data)),
        index_path=str(index_file),
        index_exists=index_file.is_file(),
        active_archives=active,
        archive_bytes=size,
        symlinks_supported=_safe(lambda: _symlinks(data)),
        git_found=git_found,
        git_version=git_version,
        shell=os.environ.get("SHELL") or os.environ.get("COMSPEC"),
        hook_installed="unknown",
    )
