import json
from pathlib import Path

import pytest
from fixtures.cli import run

from dormant import doctor, update
from dormant.errors import UpdateError

KEYS = set(doctor.Report.__dataclass_fields__)


def test_gather_missing_index(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DORMANT_DATA_DIR", str(tmp_path / "nope"))
    r = doctor.gather()
    assert not r.data_dir_exists
    assert not r.index_exists
    assert r.active_archives == 0
    assert not (tmp_path / "nope").exists()  # read-only
    assert r.hook_installed == "unknown"


def test_checks_never_raise(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DORMANT_DATA_DIR", str(tmp_path))
    (tmp_path / "index.sqlite3").write_text("not a database")

    def boom(*_: object) -> None:
        raise OSError("boom")

    monkeypatch.setattr(doctor._platform, "free_bytes", boom)
    monkeypatch.setattr(update, "install_method", boom)
    monkeypatch.setattr(update, "_tool", boom)
    r = doctor.gather()
    assert str(r.active_archives).startswith("error:")
    assert r.data_dir_free_bytes == "error: boom"
    assert r.install_method == "error: boom"
    assert r.git_version == "error: boom"


def test_git_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(*_: object) -> None:
        raise UpdateError("no git")

    monkeypatch.setattr(update, "_tool", missing)
    assert doctor._git_version() == (False, None)


def test_cli_json_keys(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DORMANT_DATA_DIR", str(tmp_path))
    res = run("doctor", "--json")
    assert res.exit_code == 0
    assert set(json.loads(res.stdout)) == KEYS


def test_cli_table(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DORMANT_DATA_DIR", str(tmp_path))
    res = run("doctor")
    assert res.exit_code == 0
    assert "dormant_version" in res.stdout
