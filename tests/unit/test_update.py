import os
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from dormant import update
from dormant.cli import app
from dormant.errors import UpdateError

EXE = ".exe" if sys.platform == "win32" else ""


def _fake_tool(folder: Path, name: str) -> Path:
    folder.mkdir(exist_ok=True)
    exe = folder / (name + EXE)
    exe.write_text("")
    exe.chmod(0o755)
    return exe


@pytest.mark.parametrize(
    ("receipt", "args"),
    [
        ("uv-receipt.toml", ["uv", "tool", "upgrade", "dormant"]),
        ("pipx_metadata.json", ["pipx", "upgrade", "dormant"]),
    ],
)
def test_detects_tool_installs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, receipt: str, args: list[str]
) -> None:
    bin_dir = tmp_path / "bin"
    _fake_tool(bin_dir, args[0])
    monkeypatch.setenv("PATH", str(bin_dir))
    (tmp_path / receipt).write_text("")
    argv = update.upgrade_command(tmp_path)
    assert Path(argv[0]).parent == bin_dir
    assert argv[1:] == args[1:]


def test_ignores_tool_in_current_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    planted = tmp_path / "repo"
    _fake_tool(planted, "uv")  # e.g. a uv.exe committed to a cloned repo
    monkeypatch.chdir(planted)
    monkeypatch.setenv("PATH", os.pathsep.join(["", ".", str(tmp_path / "empty")]))
    (tmp_path / "uv-receipt.toml").write_text("")
    with pytest.raises(UpdateError, match="not on PATH"):
        update.upgrade_command(tmp_path)


def test_tool_missing_from_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "uv-receipt.toml").write_text("")
    monkeypatch.setattr(update.shutil, "which", lambda name, path=None: None)
    with pytest.raises(UpdateError, match="uv is not on PATH"):
        update.upgrade_command(tmp_path)


def test_falls_back_to_pip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(update, "_is_editable", lambda: False)
    monkeypatch.setattr(update.importlib.util, "find_spec", lambda name: object())
    argv = update.upgrade_command(tmp_path)
    assert argv == [sys.executable, "-m", "pip", "install", "--upgrade", "dormant"]


def test_refuses_source_checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(update, "_is_editable", lambda: True)
    with pytest.raises(UpdateError, match="source checkout"):
        update.upgrade_command(tmp_path)


def test_dev_install_is_editable() -> None:
    assert update._is_editable()  # this test suite runs from `uv sync`


def test_cli_runs_upgrade(monkeypatch: pytest.MonkeyPatch) -> None:
    ran: list[list[str]] = []
    monkeypatch.setattr(update, "upgrade_command", lambda: ["pipx", "upgrade", "dormant"])

    def fake_run(cmd: list[str], check: bool) -> subprocess.CompletedProcess[bytes]:
        ran.append(cmd)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(subprocess, "run", fake_run)
    result = CliRunner().invoke(app, ["update", "--yes"])
    assert result.exit_code == 0, result.output
    assert ran == [["pipx", "upgrade", "dormant"]]


def test_cli_reports_failed_upgrade(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(update, "upgrade_command", lambda: ["pipx", "upgrade", "dormant"])
    monkeypatch.setattr(subprocess, "run", lambda cmd, check: subprocess.CompletedProcess(cmd, 2))
    result = CliRunner().invoke(app, ["update", "--yes"])
    assert result.exit_code == 1


def test_cli_maps_update_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom() -> list[str]:
        raise UpdateError("source checkout")

    monkeypatch.setattr(update, "upgrade_command", boom)
    result = CliRunner().invoke(app, ["update", "--yes"])
    assert result.exit_code == 1
    assert "source checkout" in result.output


def _win_install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    scripts = tmp_path / "venv" / "Scripts"
    scripts.mkdir(parents=True)
    exe = scripts / "dormant.exe"
    exe.write_text("launcher")
    monkeypatch.setattr(update.sys, "platform", "win32")
    monkeypatch.setattr(update.sys, "prefix", str(tmp_path / "venv"))
    monkeypatch.setattr(update.sys, "executable", str(scripts / "python.exe"))
    monkeypatch.setattr(update.sys, "argv", [str(exe)])
    monkeypatch.setenv("UV_TOOL_BIN_DIR", str(tmp_path / "uvbin"))
    monkeypatch.setenv("PIPX_BIN_DIR", str(tmp_path / "pipxbin"))
    return exe


def test_move_aside_and_restore(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    exe = _win_install(tmp_path, monkeypatch)
    moved = update.move_aside()
    assert len(moved) == 1
    assert not exe.exists()
    assert moved[0][1].name.startswith("dormant.exe.old-")
    exe.write_text("partial new")  # installer left something behind
    update.restore(moved)
    assert exe.read_text() == "launcher"


def test_cleanup_old_removes_leftovers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    exe = _win_install(tmp_path, monkeypatch)
    old = exe.with_name("dormant.exe.old-abcd")
    old.write_text("x")
    update.cleanup_old()
    assert not old.exists()
    assert exe.exists()


def test_launchers_ignores_foreign_exe(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _win_install(tmp_path, monkeypatch)
    elsewhere = tmp_path / "other"
    elsewhere.mkdir()
    (elsewhere / "dormant.exe").write_text("x")
    monkeypatch.setattr(update.sys, "argv", [str(elsewhere / "dormant.exe")])
    assert [p.parent for p in update.launchers()] == [(tmp_path / "venv" / "Scripts").resolve()]


def test_launchers_empty_off_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(update.sys, "platform", "linux")
    assert update.launchers() == []


def test_restore_after_success_keeps_aside_when_new_exe_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    exe = _win_install(tmp_path, monkeypatch)
    moved = update.move_aside()
    exe.write_text("new")
    update.restore(moved, upgraded=True)
    assert exe.read_text() == "new"
    assert moved[0][1].exists()


def test_restore_after_success_restores_when_installer_left_it_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    exe = _win_install(tmp_path, monkeypatch)
    moved = update.move_aside()
    update.restore(moved, upgraded=True)  # "Nothing to upgrade": no new exe appeared
    assert exe.read_text() == "launcher"
    assert not moved[0][1].exists()
