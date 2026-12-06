"""Optional timing collector behind ``scan --profile``: where did the scan time go."""

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

TOTAL = "scan total"  # whole project discovery; "directory walk" is what is left of it
_NESTED = ("git-tracked check", "size counting")


@dataclass(slots=True)
class Profile:
    """Seconds spent per phase, and per project (all phases that name a project)."""

    phases: dict[str, float] = field(default_factory=dict)
    projects: dict[Path, float] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def add(self, phase: str, seconds: float, project: Path | None = None) -> None:
        """Accumulate ``seconds`` under ``phase`` (and ``project`` when given)."""
        with self._lock:
            self.phases[phase] = self.phases.get(phase, 0.0) + seconds
            if project is not None:
                self.projects[project] = self.projects.get(project, 0.0) + seconds


_active: Profile | None = None


def enable() -> Profile:
    """Start collecting; ``timed`` blocks record into the returned profile."""
    global _active
    _active = Profile()
    return _active


def disable() -> None:
    """Stop collecting."""
    global _active
    _active = None


@contextmanager
def timed(phase: str, project: Path | None = None) -> Iterator[None]:
    """Time the block into the active profile; a no-op when profiling is off."""
    prof = _active
    if prof is None:
        yield
        return
    start = time.perf_counter()
    try:
        yield
    finally:
        prof.add(phase, time.perf_counter() - start, project)


def report(prof: Profile, top: int = 5) -> str:
    """Format phase totals and the ``top`` slowest projects.

    Args:
        prof: A finished profile.
        top: How many slow projects to list.

    Returns:
        Multi-line text.
    """
    phases = {k: v for k, v in prof.phases.items() if k != TOTAL}
    if TOTAL in prof.phases:
        walk = prof.phases[TOTAL] - sum(prof.phases.get(k, 0.0) for k in _NESTED)
        phases["directory walk"] = max(walk, 0.0)
    lines = ["Where the time went:"]
    for name, secs in sorted(phases.items(), key=lambda kv: -kv[1]):
        lines.append(f"  {name:<28}{secs:>7.2f} s")
    slow = sorted(prof.projects.items(), key=lambda kv: -kv[1])[:top]
    if slow:
        lines.append(f"Slowest {len(slow)} projects:")
        lines += [f"  {secs:>7.2f} s  {path}" for path, secs in slow]
    return "\n".join(lines)
