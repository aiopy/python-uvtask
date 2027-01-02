import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tomllib import loads

import pytest

from uvtask import migration
from uvtask.migration import MigrationError, format_entry, insert_entries, migrate

DUMP = {"recipes": {name: {"name": name, "body": [["echo"]], "dependencies": [], "priors": 0, "parameters": []} for name in ("a", "b")}}


class TestFormat:
    @pytest.mark.parametrize(
        "value",
        [
            "plain",
            'a "b"',
            "a 'b'",
            "'\"\\",
            "a\nb",
            'a\n"',
            'a\n"""b"""\\\n\\"',
            "tab\tesc\x1b\x7f",
            "ñ 🚀",
            ["a", "b"],
            ["x" * 90, 'y\n"'],
            {"command": ["x" * 120, "y"]},
            {},
        ],
    )
    def test_round_trip(self, value: object) -> None:
        assert loads(format_entry("a:b", value)) == {"a:b": value}


class TestInsert:
    ENTRIES = ('b = "2"',)

    @pytest.mark.parametrize(
        ("content", "expected"),
        [
            ("", '[tool.x]\nb = "2"\n'),
            ("[project]", '[project]\n\n[tool.x]\nb = "2"\n'),
            ('[tool.x]\na = "1"', '[tool.x]\na = "1"\nb = "2"\n'),
            ('[tool.x] # c\na = "1"\n\n# About y\n[y]\n', '[tool.x] # c\na = "1"\nb = "2"\n\n# About y\n[y]\n'),
            ('[tool.x]\na = """\n[y]\n"""\n', '[tool.x]\nb = "2"\na = """\n[y]\n"""\n'),
            ('[tool.x.a]\nc = "1"\n', '[tool.x.a]\nc = "1"\n\n[tool.x]\nb = "2"\n'),
        ],
    )
    def test_leaves_the_rest_as_it_is(self, content: str, expected: str) -> None:
        assert insert_entries(content, "tool.x", [*self.ENTRIES]) == expected

    def test_refuses_what_it_cannot_change(self) -> None:
        with pytest.raises(MigrationError, match="paste them yourself"):
            insert_entries('tool.x = { a = "1" }\n', "tool.x", [*self.ENTRIES])


class TestMigrate:
    @pytest.fixture(autouse=True)
    def project(self, temp_dir: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        monkeypatch.chdir(temp_dir)
        monkeypatch.setenv("NO_COLOR", "1")
        monkeypatch.setattr(migration, "_dump_justfile", lambda: json.dumps(DUMP).encode())
        (temp_dir / "justfile").write_text("b:\n  echo\n@a x='1':\n  echo\n[macos]\na:\n  echo\n", encoding="utf-8")
        (temp_dir / "pyproject.toml").write_bytes(b'[tool.uvtask.run-script]\r\nc = "3"\r\n')
        return temp_dir

    def test_prints_and_changes_nothing(self, project: Path, capsys: pytest.CaptureFixture[str]) -> None:
        before = (project / "pyproject.toml").read_bytes()
        migrate("just", write=False)
        output = capsys.readouterr()
        assert output.out == '[tool.uvtask.run-script]\nb = "echo"\na = "echo"\n'
        assert "recipes for other systems are not here (macos)" in output.err
        assert "uvtask --migrate just --write" in output.err
        assert (project / "pyproject.toml").read_bytes() == before

    def test_writes_with_the_same_line_endings(self, project: Path) -> None:
        migrate("just", write=True)
        assert (project / "pyproject.toml").read_bytes() == b'[tool.uvtask.run-script]\r\nc = "3"\r\nb = "echo"\r\na = "echo"\r\n'
        with pytest.raises(MigrationError, match="nothing to add"):
            migrate("just", write=True)

    def test_unknown_output(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(migration, "_dump_justfile", lambda: b"[]")
        with pytest.raises(MigrationError, match="try a newer one"):
            migrate("just", write=False)


class TestCommandLine:
    @pytest.mark.parametrize(
        ("args", "code", "message"),
        [
            (["--migrate", "just"], 1, "just is not installed"),
            (["--migrate=just", "--write"], 1, "just is not installed"),
            (["--write"], 2, "needs --migrate"),
            (["--migrate", "make"], 2, "invalid choice"),
            (["--migrate", "just", "test"], 2, "unrecognized arguments"),
        ],
    )
    def test_errors(self, temp_dir: Path, args: list[str], code: int, message: str) -> None:
        (temp_dir / "pyproject.toml").touch()
        env = {**os.environ, "PATH": str(temp_dir), "PYTHONPATH": str(Path(migration.__file__).parent.parent)}
        result = subprocess.run([sys.executable, "-m", "uvtask", *args], cwd=temp_dir, env=env, capture_output=True, text=True, check=False)
        assert result.returncode == code
        assert message in result.stderr

    @pytest.mark.skipif(shutil.which("just") is None, reason="just is not installed")
    def test_just_errors(self, temp_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        (temp_dir / "pyproject.toml").touch()
        (temp_dir / "justfile").write_text("a: b\n", encoding="utf-8")
        monkeypatch.chdir(temp_dir)
        with pytest.raises(MigrationError, match="unknown dependency"):
            migrate("just", write=False)
