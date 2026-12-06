"""``dormant update``: upgrade Dormant with the tool that installed it.

Dormant itself makes no network request (invariant 8): it runs the user's own
``uv``, ``pipx`` or ``pip``, which fetches the new version from PyPI.
"""

import contextlib
import importlib.metadata
import importlib.util
import json
import os
import secrets
import shutil
import sys
from pathlib import Path

from dormant.errors import UpdateError

DIST = "dormant"


def _is_editable() -> bool:
    """True when running from a source checkout (``pip install -e`` / ``uv sync``)."""
    try:
        raw = importlib.metadata.distribution(DIST).read_text("direct_url.json")
    except importlib.metadata.PackageNotFoundError:
        return False
    if not raw:
        return False
    info = json.loads(raw)
    return bool(isinstance(info, dict) and info.get("dir_info", {}).get("editable"))


def _tool(name: str, *args: str) -> list[str]:
    """Find ``name`` on PATH only, never in the current directory (CWE-427).

    On Windows ``shutil.which`` searches the current directory first, so ``dormant
    update`` run inside a cloned repo could execute a planted ``uv.exe``. Only a hit
    in one of PATH's own absolute directories is accepted.
    """
    dirs = [d for d in os.environ.get("PATH", "").split(os.pathsep) if Path(d).is_absolute()]
    exe = shutil.which(name, path=os.pathsep.join(dirs))
    allowed = {os.path.normcase(os.path.abspath(d)) for d in dirs}  # noqa: PTH100
    if exe is None or os.path.normcase(os.path.dirname(os.path.abspath(exe))) not in allowed:  # noqa: PTH100, PTH120
        raise UpdateError(f"Dormant was installed with {name}, but {name} is not on PATH")
    return [exe, *args]


def install_method(prefix: Path | None = None) -> str:
    """Name how the running Dormant was installed.

    Args:
        prefix: The environment Dormant runs in (default: ``sys.prefix``).

    Returns:
        ``"uv tool"``, ``"pipx"``, ``"source checkout"`` or ``"pip"``.
    """
    env = Path(sys.prefix) if prefix is None else prefix
    if (env / "uv-receipt.toml").is_file():  # written by `uv tool install`
        return "uv tool"
    if (env / "pipx_metadata.json").is_file():  # written by `pipx install`
        return "pipx"
    return "source checkout" if _is_editable() else "pip"


def upgrade_command(prefix: Path | None = None) -> list[str]:
    """Return the argv that upgrades the running Dormant install.

    Args:
        prefix: The environment Dormant runs in (default: ``sys.prefix``).

    Returns:
        ``uv tool upgrade``, ``pipx upgrade`` or ``pip install --upgrade``, as a list.

    Raises:
        UpdateError: Running from a source checkout, or the installer is missing.
    """
    env = Path(sys.prefix) if prefix is None else prefix
    method = install_method(env)
    if method == "uv tool":
        return _tool("uv", "tool", "upgrade", DIST)
    if method == "pipx":
        return _tool("pipx", "upgrade", DIST)
    if method == "source checkout":
        raise UpdateError("Dormant is running from a source checkout; update it with git pull")
    if importlib.util.find_spec("pip") is None:
        raise UpdateError(f"no pip in {env}; upgrade Dormant with the tool you installed it with")
    return [sys.executable, "-m", "pip", "install", "--upgrade", DIST]


def _launcher_dirs() -> set[Path]:
    """Directories where this install's own ``dormant.exe`` may live."""
    home = Path.home()
    dirs = {Path(sys.prefix) / "Scripts", Path(sys.executable).parent}
    dirs.add(Path(os.environ.get("UV_TOOL_BIN_DIR") or home / ".local" / "bin"))
    dirs.add(Path(os.environ.get("PIPX_BIN_DIR") or home / ".local" / "bin"))
    return {Path(os.path.normcase(os.path.abspath(d))) for d in dirs}  # noqa: PTH100


def launchers() -> list[Path]:
    """The running ``dormant.exe`` launchers an installer could fail to replace (Windows).

    Only files named ``dormant.exe`` inside the install's own Scripts dir or the uv/pipx
    bin dir qualify, so an arbitrary ``sys.argv[0]`` is never touched.
    """
    if sys.platform != "win32":
        return []
    allowed = _launcher_dirs()
    found: list[Path] = []
    for cand in (Path(sys.argv[0]), Path(sys.prefix) / "Scripts" / f"{DIST}.exe"):
        try:
            cand = cand.resolve()
        except OSError:
            continue
        ok = cand.name.lower() == f"{DIST}.exe" and cand.is_file() and cand not in found
        if ok and Path(os.path.normcase(cand.parent)) in allowed:
            found.append(cand)
    return found


def cleanup_old() -> None:
    """Best-effort delete of ``dormant.exe.old-*`` files left by an earlier update."""
    for exe in launchers():
        for old in exe.parent.glob(f"{exe.name}.old-*"):
            # ponytail: may still be locked by another running dormant; retried next update
            with contextlib.suppress(OSError):
                old.unlink()


def move_aside() -> list[tuple[Path, Path]]:
    """Rename running launchers to ``dormant.exe.old-<random>`` (Windows allows it).

    Returns:
        ``(original, renamed)`` pairs, for ``restore`` if the upgrade fails.
    """
    moved: list[tuple[Path, Path]] = []
    for exe in launchers():
        aside = exe.with_name(f"{exe.name}.old-{secrets.token_hex(4)}")
        try:
            exe.rename(aside)
        except OSError:
            continue  # the installer will report any real failure
        moved.append((exe, aside))
    return moved


def restore(moved: list[tuple[Path, Path]], *, upgraded: bool = False) -> None:
    """Put launchers back after the installer ran.

    After a failed upgrade every launcher is restored, replacing any partial new one.
    After a successful one, only launchers the installer did not rewrite are restored
    (``pip``/``uv`` exit 0 without touching the script when already up to date); the
    others stay aside for ``cleanup_old``.
    """
    for exe, aside in moved:
        if upgraded and exe.exists():
            continue
        # ponytail: on failure the .old file stays and holds the working copy
        with contextlib.suppress(OSError):
            aside.replace(exe)
