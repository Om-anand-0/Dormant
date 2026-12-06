"""``dormant update``: upgrade Dormant with the tool that installed it.

Dormant itself makes no network request (invariant 8): it runs the user's own
``uv``, ``pipx`` or ``pip``, which fetches the new version from PyPI.
"""

import importlib.metadata
import importlib.util
import json
import os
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
    if (env / "uv-receipt.toml").is_file():  # written by `uv tool install`
        return _tool("uv", "tool", "upgrade", DIST)
    if (env / "pipx_metadata.json").is_file():  # written by `pipx install`
        return _tool("pipx", "upgrade", DIST)
    if _is_editable():
        raise UpdateError("Dormant is running from a source checkout; update it with git pull")
    if importlib.util.find_spec("pip") is None:
        raise UpdateError(f"no pip in {env}; upgrade Dormant with the tool you installed it with")
    return [sys.executable, "-m", "pip", "install", "--upgrade", DIST]
