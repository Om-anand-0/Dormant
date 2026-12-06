from pathlib import Path

from fixtures.trees import make_node_project
from typer.testing import CliRunner

from dormant.cli import app, scan_footer
from dormant.hibernation import Action, Op, skip_breakdown


def test_scan_footer_in_table_output(tmp_path: Path) -> None:
    make_node_project(tmp_path / "app")
    result = CliRunner().invoke(app, ["scan", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert "Scanned 1 project in " in result.output


def test_scan_footer_text() -> None:
    assert scan_footer(412, 6.34) == "Scanned 412 projects in 6.3 s"
    assert scan_footer(1, 0.04) == "Scanned 1 project in 0.0 s"


def test_skip_breakdown_groups_reasons() -> None:
    def skip(reason: str) -> Action:
        return Action(Path("p"), Path("p/t"), "dependencies", Op.SKIP, 0, reason)

    actions = [
        skip("project is in use by a running process"),
        skip("project is in use by a running process"),
        skip("contains git-tracked files"),
        skip("under min_archive_size (1 MB); archiving would not save space"),
        skip("???"),
        Action(Path("p"), Path("p/x"), "cache", Op.DELETE, 0),
    ]
    assert skip_breakdown(actions) == {
        "in use": 2,
        "git-tracked": 1,
        "too small": 1,
        "other": 1,
    }
