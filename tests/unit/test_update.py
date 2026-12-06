import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from dormant import update
from dormant.cli import app
from dormant.errors import UpdateError


@pytest.fixture
def on_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(update.shutil, "which", lambda name: f"/bin/{name}")


@pytest.mark.usefixtures("on_path")
@pytest.mark.parametrize(
    ("receipt", "argv"),
    [
        ("uv-receipt.toml", ["/bin/uv", "tool", "upgrade", "dormant"]),
        ("pipx_metadata.json", ["/bin/pipx", "upgrade", "dormant"]),
    ],
)
def test_detects_tool_installs(tmp_path: Path, receipt: str, argv: list[str]) -> None:
    (tmp_path / receipt).write_text("")
    assert update.upgrade_command(tmp_path) == argv


def test_tool_missing_from_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "uv-receipt.toml").write_text("")
    monkeypatch.setattr(update.shutil, "which", lambda name: None)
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
