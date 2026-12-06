"""``prune --max-store-size``: only lockfile-backed dependency archives become reinstall-on-wake."""

import dataclasses
import os
import sys
from pathlib import Path

import pytest
from fixtures.cli import age, records, run, run_json
from fixtures.trees import Fixture, snapshot

from dormant import config, prune, purge
from dormant.index import ArchiveState, Index


def _hibernate(root: Path) -> None:
    age(root)
    assert run("hibernate", root, "--yes").exit_code == 0


@pytest.fixture
def fake_reinstall(monkeypatch: pytest.MonkeyPatch) -> None:
    real = purge.run_reinstall
    snippet = "import pathlib; p = pathlib.Path('node_modules/dep'); p.mkdir(parents=True)"
    monkeypatch.setattr(
        purge, "run_reinstall", lambda argv, cwd: real([sys.executable, "-c", snippet], cwd)
    )


def test_converts_then_wake_reinstalls(node_project: Fixture, fake_reinstall: None) -> None:
    root = node_project.project_root
    _hibernate(root)
    (rec,) = records()
    assert rec.archive_path is not None
    data = run_json("prune", "--max-store-size", "1B", "--yes")
    assert isinstance(data, dict)
    assert data["store_limit"]["reinstall_on_wake"][0]["status"] == "converted"
    (rec2,) = records()
    assert rec2.state == ArchiveState.PURGED
    assert rec2.archive_path is None
    assert rec2.reinstall == ("npm", "ci")
    assert not rec.archive_path.exists()
    assert (root / ".dormant" / "state").is_file()
    assert run("wake", root).exit_code == 0
    assert (node_project.target / "dep").is_dir()


def test_dry_run_and_under_limit_change_nothing(node_project: Fixture) -> None:
    _hibernate(node_project.project_root)
    data = run_json("prune", "--max-store-size", "1B")
    assert isinstance(data, dict)
    assert data["dry_run"] is True
    assert [r.state for r in records()] == [ArchiveState.ACTIVE]
    assert run("prune", "--max-store-size", "1B").exit_code == 3
    assert run("prune", "--max-store-size", "10GB", "--yes").exit_code == 0
    assert [r.state for r in records()] == [ArchiveState.ACTIVE]


def test_no_lockfile_keeps_archive_and_exits_4(node_project: Fixture) -> None:
    root = node_project.project_root
    _hibernate(root)
    (root / "package-lock.json").unlink()
    assert run("prune", "--max-store-size", "1B", "--yes").exit_code == 4
    (rec,) = records()
    assert rec.state == ArchiveState.ACTIVE
    assert rec.archive_path is not None
    assert rec.archive_path.is_file()


def test_config_key_enables_it(node_project: Fixture) -> None:
    _hibernate(node_project.project_root)
    assert run("prune", "--yes").exit_code == 0
    assert [r.state for r in records()] == [ArchiveState.ACTIVE]
    (config.data_dir() / "config.toml").write_text('max_store_size = "1B"\n')
    assert run("prune", "--yes").exit_code == 0
    assert [r.state for r in records()] == [ArchiveState.PURGED]


def test_build_kind_never_eligible(node_project: Fixture) -> None:
    _hibernate(node_project.project_root)
    (rec,) = records()
    assert prune.convertible(rec) is not None
    assert prune.convertible(dataclasses.replace(rec, kind="build")) is None


def test_selection_is_oldest_first_and_stops_at_limit(node_project: Fixture) -> None:
    _hibernate(node_project.project_root)
    (rec,) = records()
    root = rec.project_root
    older = dataclasses.replace(rec, id="a" * 32, created_at=rec.created_at - 10)
    newer = dataclasses.replace(rec, id="b" * 32, created_at=rec.created_at + 10)
    with Index(config.index_path()) as index:
        index.add(older)
        index.add(newer)
        size = rec.archive_bytes
        plan = prune.plan_store_limit(index, size)  # 3 archives: free the 2 oldest
        assert [c.record.id for c in plan.conversions] == ["a" * 32, rec.id]
        assert plan.shortfall == 0
        assert prune.plan_store_limit(index, 10 * size).conversions == ()
    assert root.is_dir()


@pytest.mark.parametrize("step", ["mark_purged", "unlink"])
def test_crash_around_the_index_update(
    node_project: Fixture, fake_reinstall: None, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    root = node_project.project_root
    before = snapshot(node_project.target)
    _hibernate(root)
    (rec,) = records()
    assert rec.archive_path is not None
    archive = rec.archive_path
    patch = monkeypatch.context()  # not monkeypatch.undo(): that would also drop the data-dir env
    mp = patch.__enter__()
    if step == "mark_purged":  # crash BEFORE the index update: archive and ACTIVE row untouched

        def boom(*a: object, **k: object) -> None:
            raise OSError("injected")

        mp.setattr(Index, "mark_purged", boom)
    else:  # crash AFTER the index update, before the file delete: orphan file, valid PURGED row
        real = Path.unlink

        def unlink(self: Path, *a: object, **k: object) -> None:
            if self == Path(os.path.realpath(archive)):
                raise OSError("injected")
            real(self, *a, **k)  # type: ignore[arg-type]

        mp.setattr(Path, "unlink", unlink)
    run("prune", "--max-store-size", "1B", "--yes")
    patch.__exit__(None, None, None)
    (after,) = records()
    if step == "mark_purged":
        assert (after.state, archive.exists()) == (ArchiveState.ACTIVE, True)
    else:
        assert (after.state, after.archive_path) == (ArchiveState.PURGED, None)
    assert run("wake", root).exit_code == 0
    if step == "mark_purged":
        assert snapshot(node_project.target) == before
    else:
        assert (node_project.target / "dep").is_dir()
