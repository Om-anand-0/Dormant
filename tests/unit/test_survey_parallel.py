from pathlib import Path

import pytest
from fixtures.cli import git
from fixtures.trees import make_node_project

from dormant import survey


def _repo(path: Path) -> None:
    make_node_project(path)
    git(path, "init", "-q")
    git(path, "add", "package.json")
    git(path, "commit", "-qm", "init")


def _snapshot(root: Path) -> list[tuple[str, float, bool, int]]:
    rows = survey.survey(root, {"dependencies"}, None)
    return [(str(r.project.root), r.last_activity, r.in_use, r.reclaimable) for r in rows]


def test_parallel_matches_sequential(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for i in range(12):
        _repo(tmp_path / f"p{i}")
    monkeypatch.setattr(survey, "_workers", lambda: 1)
    sequential = _snapshot(tmp_path)
    monkeypatch.setattr(survey, "_workers", lambda: 8)
    parallel = _snapshot(tmp_path)
    assert len(sequential) == 12
    assert parallel == sequential


def test_workers_bounded() -> None:
    assert 1 <= survey._workers() <= 8
