import plistlib
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from dormant import schedule as sch
from dormant.cli import app
from dormant.errors import ScheduleError

HOME = Path("/home/u")
ARGV = ["/opt/my tools/dormant", "hibernate", "/home/u", "--older", "90d", "--yes"]


def test_job_argv() -> None:
    argv = sch.job_argv(Path("p"), "30d", ["dormant"])
    assert argv[:2] == ["dormant", "hibernate"]
    assert Path(argv[2]).is_absolute()
    assert argv[3:] == ["--older", "30d", "--yes"]


def test_schtasks_quotes_command() -> None:
    cmd = sch.schtasks_create(
        ["C:\\Program Files\\d.exe", "hibernate", "C:\\a b"], sch.Every.WEEKLY
    )
    assert cmd[:6] == (sch._schtasks(), "/Create", "/SC", "WEEKLY", "/TN", "Dormant hibernate")
    assert cmd[cmd.index("/TR") + 1] == '"C:\\Program Files\\d.exe" hibernate "C:\\a b"'
    assert cmd[-1] == "/F"


def test_parse_schtasks() -> None:
    out = 'TaskName:  \\Dormant hibernate\nTask To Run:  "C:\\d.exe" hibernate\n'
    assert sch.parse_schtasks(out) == '"C:\\d.exe" hibernate'
    assert sch.parse_schtasks("nothing") is None


def test_systemd_files() -> None:
    svc = sch.systemd_service(ARGV)
    assert 'ExecStart="/opt/my tools/dormant" hibernate /home/u --older 90d --yes' in svc
    assert sch.parse_systemd(svc) == '"/opt/my tools/dormant" hibernate /home/u --older 90d --yes'
    assert "OnCalendar=weekly" in sch.systemd_timer(sch.Every.WEEKLY)
    assert sch.systemd_dir("/x", HOME) == Path("/x/systemd/user")
    assert sch.systemd_dir(None, HOME) == HOME / ".config" / "systemd" / "user"


def test_launchd_plist() -> None:
    data = plistlib.loads(sch.launchd_plist(ARGV, sch.Every.WEEKLY))
    assert data["Label"] == "dev.dormant.hibernate"
    assert data["ProgramArguments"] == ARGV
    assert data["StartCalendarInterval"] == {"Hour": 3, "Minute": 0, "Weekday": 0}
    daily = plistlib.loads(sch.launchd_plist(ARGV, sch.Every.DAILY))
    assert "Weekday" not in daily["StartCalendarInterval"]


def test_plans_per_system() -> None:
    win = sch.plan_add("windows", ARGV, sch.Every.DAILY, home=HOME, xdg=None, uid=501)
    assert isinstance(win[0], sch.Run)
    lin = sch.plan_add("linux", ARGV, sch.Every.DAILY, home=HOME, xdg=None, uid=501)
    assert [type(s).__name__ for s in lin] == ["Write", "Write", "Run", "Run"]
    mac = sch.plan_add("darwin", ARGV, sch.Every.DAILY, home=HOME, xdg=None, uid=501)
    runs = [s.argv for s in mac if isinstance(s, sch.Run)]
    assert runs[-1][:3] == ("launchctl", "bootstrap", "gui/501")
    rm = {"home": HOME, "xdg": None, "uid": 501}
    assert sch.plan_remove("windows", **rm) == (sch.Run(sch.schtasks_delete()),)
    assert any(isinstance(s, sch.Delete) for s in sch.plan_remove("linux", **rm))
    assert any(isinstance(s, sch.Delete) for s in sch.plan_remove("darwin", **rm))
    assert sch.describe(lin)


def test_check_tools_systemctl_hint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sch, "_find", lambda _n: None)
    steps = sch.plan_add("linux", ARGV, sch.Every.DAILY, home=HOME, xdg=None, uid=1)
    with pytest.raises(ScheduleError, match="cron"):
        sch.check_tools(steps)


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[tuple[str, ...]]:
    """Pretend to be Linux with a tmp home; record subprocess calls instead of running."""
    calls: list[tuple[str, ...]] = []

    def run(argv: tuple[str, ...], **_: object) -> subprocess.CompletedProcess[str]:
        calls.append(tuple(argv))
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(sch.subprocess, "run", run)
    monkeypatch.setattr(sch, "_find", lambda n: f"/bin/{n}")
    monkeypatch.setattr(sch, "current_system", lambda: "linux")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    return calls


def test_cli_add_show_remove(fake: list[tuple[str, ...]], tmp_path: Path) -> None:
    r = CliRunner()
    res = r.invoke(app, ["schedule", "add", str(tmp_path), "--every", "weekly", "--yes"])
    assert res.exit_code == 0, res.output
    unit = tmp_path / "cfg" / "systemd" / "user"
    assert "OnCalendar=weekly" in (unit / "dormant-hibernate.timer").read_text()
    assert ("/bin/systemctl", "--user", "enable", "--now", "dormant-hibernate.timer") in fake
    show = r.invoke(app, ["schedule", "show", "--json"])
    assert '"scheduled": true' in show.output
    assert "--older 90d" in show.output
    assert r.invoke(app, ["schedule", "remove", "--yes"]).exit_code == 0
    assert not (unit / "dormant-hibernate.service").exists()
    assert "not scheduled" in r.invoke(app, ["schedule", "show"]).output
    assert "no scheduled job" in r.invoke(app, ["schedule", "remove", "--yes"]).output


def test_cli_add_needs_confirmation(fake: list[tuple[str, ...]], tmp_path: Path) -> None:
    res = CliRunner().invoke(app, ["schedule", "add", str(tmp_path)])
    assert res.exit_code == 3
    assert not fake


def test_cli_add_bad_older(fake: list[tuple[str, ...]]) -> None:
    res = CliRunner().invoke(app, ["schedule", "add", "--older", "soon", "--yes"])
    assert res.exit_code == 2


def test_launcher_never_uses_cwd(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    (tmp_path / "dormant.exe").write_text("planted")
    (tmp_path / "dormant").write_text("planted")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", "")
    argv = sch.job_argv(tmp_path, "90d", sch.launcher())
    assert argv[:3] == [sys.executable, "-m", "dormant"]
    assert not any("planted" in a or a.endswith("dormant.exe") for a in argv)
    assert sch._find("systemctl") is None


def test_control_chars_refused(fake: list[tuple[str, ...]], tmp_path: Path) -> None:
    bad = tmp_path / "a\nExecStart=evil"
    with pytest.raises(ScheduleError):
        sch.job_argv(bad, "90d", sch.launcher())
    assert not fake
    assert not (tmp_path / "cfg").exists()
