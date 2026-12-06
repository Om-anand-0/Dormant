"""Run ``dormant hibernate`` on a timer: Task Scheduler, systemd user timer or launchd.

Each backend has small pure functions that build the files and argv lists. ``apply`` is the
only part that touches the machine. There is exactly one job; adding again replaces it.
"""

import os
import plistlib
import shlex
import subprocess
import sys
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from dormant.errors import ScheduleError, UpdateError
from dormant.update import _tool

TASK_NAME = "Dormant hibernate"
UNIT = "dormant-hibernate"
LABEL = "dev.dormant.hibernate"
_HOUR = 3  # all backends run at 03:00 local time


class Every(StrEnum):
    DAILY = "daily"
    WEEKLY = "weekly"


@dataclass(frozen=True, slots=True)
class Write:
    path: Path
    data: bytes


@dataclass(frozen=True, slots=True)
class Delete:
    path: Path


@dataclass(frozen=True, slots=True)
class Run:
    argv: tuple[str, ...]
    check: bool = True


Step = Write | Delete | Run


def current_system() -> str:
    """Return ``windows``, ``linux`` or ``darwin``; raise on anything else."""
    system = {"win32": "windows", "linux": "linux", "darwin": "darwin"}.get(sys.platform)
    if system is None:
        raise ScheduleError(f"scheduling is not supported on {sys.platform}")
    return system


def _find(name: str) -> str | None:
    """Locate a program on PATH only, never in the current directory (CWE-427)."""
    if Path(name).is_absolute():
        return name if Path(name).is_file() else None
    try:
        return _tool(name)[0]
    except UpdateError:
        return None


def launcher() -> list[str]:
    """This install's own interpreter running ``-m dormant``; nothing on PATH or in cwd."""
    return [sys.executable, "-m", "dormant"]


def check_argv(argv: list[str]) -> None:
    """Refuse control characters (newlines would inject unit-file lines)."""
    for a in argv:
        if any(ord(c) < 32 for c in a):
            raise ScheduleError(f"refusing control characters in {a!r}")


def job_argv(path: Path, older: str, base: list[str]) -> list[str]:
    """The command the timer runs."""
    argv = [*base, "hibernate", str(path.absolute()), "--older", older, "--yes"]
    check_argv(argv)
    return argv


# --- Windows ------------------------------------------------------------------------------


def _schtasks() -> str:
    root = os.environ.get("SYSTEMROOT", r"C:\Windows")
    return str(Path(root) / "System32" / "schtasks.exe")


def schtasks_create(argv: list[str], every: Every) -> tuple[str, ...]:
    """``schtasks /Create``. Python quotes the inner command, so /TR survives spaces."""
    tr = subprocess.list2cmdline(argv)
    return (
        _schtasks(), "/Create", "/SC", every.name, "/TN", TASK_NAME,
        "/ST", f"{_HOUR:02d}:00", "/TR", tr, "/F",
    )  # fmt: skip


def schtasks_delete() -> tuple[str, ...]:
    return (_schtasks(), "/Delete", "/TN", TASK_NAME, "/F")


def schtasks_query() -> tuple[str, ...]:
    return (_schtasks(), "/Query", "/TN", TASK_NAME, "/FO", "LIST", "/V")


def parse_schtasks(output: str) -> str | None:
    """Pull the command out of ``/Query /V`` output (English label)."""
    for line in output.splitlines():
        key, _, value = line.partition(":")
        if key.strip() == "Task To Run":
            return value.strip()
    return None


# --- Linux (systemd user units) -----------------------------------------------------------


def systemd_dir(env_xdg: str | None, home: Path) -> Path:
    base = Path(env_xdg) if env_xdg else home / ".config"
    return base / "systemd" / "user"


def _unit_quote(arg: str) -> str:
    esc = arg.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$")
    return f'"{esc}"' if any(c in arg for c in " \t'\"\\") else esc


def systemd_service(argv: list[str]) -> str:
    exec_start = " ".join(_unit_quote(a) for a in argv)
    return (
        "[Unit]\nDescription=Dormant: hibernate stale dependency folders\n\n"
        f"[Service]\nType=oneshot\nExecStart={exec_start}\n"
    )


def systemd_timer(every: Every) -> str:
    return (
        "[Unit]\nDescription=Dormant: hibernate on a schedule\n\n"
        f"[Timer]\nOnCalendar={every.value}\nPersistent=true\n\n"
        "[Install]\nWantedBy=timers.target\n"
    )


def parse_systemd(service: str) -> str | None:
    for line in service.splitlines():
        if line.startswith("ExecStart="):
            return line.removeprefix("ExecStart=")
    return None


# --- macOS (launchd) ----------------------------------------------------------------------


def launchd_path(home: Path) -> Path:
    return home / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def launchd_plist(argv: list[str], every: Every) -> bytes:
    when: dict[str, int] = {"Hour": _HOUR, "Minute": 0}
    if every is Every.WEEKLY:
        when["Weekday"] = 0  # Sunday
    return plistlib.dumps({"Label": LABEL, "ProgramArguments": argv, "StartCalendarInterval": when})


# --- plans --------------------------------------------------------------------------------


def plan_add(
    system: str, argv: list[str], every: Every, *, home: Path, xdg: str | None, uid: int
) -> tuple[Step, ...]:
    """Steps that install (or replace) the job."""
    if system == "windows":
        return (Run(schtasks_create(argv, every)),)
    if system == "linux":
        d = systemd_dir(xdg, home)
        return (
            Write(d / f"{UNIT}.service", systemd_service(argv).encode()),
            Write(d / f"{UNIT}.timer", systemd_timer(every).encode()),
            Run(("systemctl", "--user", "daemon-reload")),
            Run(("systemctl", "--user", "enable", "--now", f"{UNIT}.timer")),
        )
    plist = launchd_path(home)
    return (
        Run(("launchctl", "bootout", f"gui/{uid}/{LABEL}"), check=False),
        Write(plist, launchd_plist(argv, every)),
        Run(("launchctl", "bootstrap", f"gui/{uid}", str(plist))),
    )


def plan_remove(system: str, *, home: Path, xdg: str | None, uid: int) -> tuple[Step, ...]:
    """Steps that delete the job."""
    if system == "windows":
        return (Run(schtasks_delete()),)
    if system == "linux":
        d = systemd_dir(xdg, home)
        return (
            Run(("systemctl", "--user", "disable", "--now", f"{UNIT}.timer"), check=False),
            Delete(d / f"{UNIT}.timer"),
            Delete(d / f"{UNIT}.service"),
            Run(("systemctl", "--user", "daemon-reload")),
        )
    return (
        Run(("launchctl", "bootout", f"gui/{uid}/{LABEL}"), check=False),
        Delete(launchd_path(home)),
    )


def describe(steps: tuple[Step, ...]) -> list[str]:
    """One human-readable line per step, plus file contents for writes."""
    lines: list[str] = []
    for s in steps:
        if isinstance(s, Write):
            lines.append(f"write {s.path}:")
            lines += [f"    {ln}" for ln in s.data.decode().splitlines()]
        elif isinstance(s, Delete):
            lines.append(f"delete {s.path}")
        else:
            lines.append("run: " + subprocess.list2cmdline(list(s.argv)))
    return lines


# --- side effects -------------------------------------------------------------------------


def check_tools(steps: tuple[Step, ...]) -> None:
    """Fail early, before anything is changed, if a needed program is missing."""
    for s in steps:
        if isinstance(s, Run) and _find(s.argv[0]) is None:
            hint = (
                "; systemd is required, use cron instead (crontab -e)"
                if s.argv[0] == "systemctl"
                else ""
            )
            raise ScheduleError(f"{s.argv[0]} not found{hint}")


def apply(steps: tuple[Step, ...]) -> None:
    """Perform the steps in order. The only place that writes files or runs programs."""
    for s in steps:
        if isinstance(s, Write):
            s.path.parent.mkdir(parents=True, exist_ok=True)
            s.path.write_bytes(s.data)
        elif isinstance(s, Delete):
            s.path.unlink(missing_ok=True)
        else:
            exe = _find(s.argv[0]) or s.argv[0]
            done = subprocess.run((exe, *s.argv[1:]), capture_output=True, text=True, check=False)  # noqa: S603
            if s.check and done.returncode != 0:
                detail = (done.stderr or done.stdout).strip()
                raise ScheduleError(f"{s.argv[0]} failed (exit {done.returncode}): {detail}")


def read_job(system: str, *, home: Path, xdg: str | None) -> str | None:
    """The registered command, or ``None`` when no job exists."""
    if system == "windows":
        done = subprocess.run(  # noqa: S603
            schtasks_query(), capture_output=True, text=True, check=False
        )
        return (parse_schtasks(done.stdout) or "(unknown)") if done.returncode == 0 else None
    if system == "linux":
        svc = systemd_dir(xdg, home) / f"{UNIT}.service"
        if not svc.is_file():
            return None
        return parse_systemd(svc.read_text(encoding="utf-8")) or "(unknown)"
    plist = launchd_path(home)
    if not plist.is_file():
        return None
    args = plistlib.loads(plist.read_bytes()).get("ProgramArguments", [])
    return shlex.join(args)


def current_uid() -> int:
    if sys.platform == "win32":
        return 0
    return os.getuid()
