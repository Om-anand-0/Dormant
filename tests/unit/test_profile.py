import json
from pathlib import Path

from fixtures.trees import make_node_project
from typer.testing import CliRunner

from dormant import profile
from dormant.cli import app


def test_timed_is_noop_when_off() -> None:
    profile.disable()
    with profile.timed("x", Path("p")):
        pass


def test_report_derives_walk_and_ranks_projects() -> None:
    prof = profile.Profile()
    prof.add(profile.TOTAL, 10.0)
    prof.add("size counting", 3.0, Path("big"))
    prof.add("git-tracked check", 1.0, Path("big"))
    prof.add("staleness: git log", 0.5, Path("small"))
    text = profile.report(prof, top=1)
    assert "directory walk" in text
    assert "6.00 s" in text  # 10 - 3 - 1
    assert profile.TOTAL not in text
    assert "Slowest 1 projects:" in text
    assert "big" in text
    assert "small" not in text.split("Slowest")[1]


def test_scan_profile_output(tmp_path: Path) -> None:
    make_node_project(tmp_path / "app")
    result = CliRunner().invoke(app, ["scan", str(tmp_path), "--profile"])
    assert result.exit_code == 0, result.output
    for phase in ("directory walk", "size counting", "staleness: file mtimes", "in-use check"):
        assert phase in result.output
    assert "Slowest 1 projects:" in result.output
    assert profile._active is None  # disabled again afterwards


def test_scan_profile_json_stdout_stays_parseable(tmp_path: Path) -> None:
    make_node_project(tmp_path / "app")
    result = CliRunner().invoke(app, ["scan", str(tmp_path), "--json", "--profile"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)[0]["root"] == str(tmp_path / "app")
    assert "Where the time went" in result.stderr
