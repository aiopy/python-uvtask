"""Runs the same recipes with just and, once converted, with uvtask."""

import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from uvtask import migration

PROJECT_ROOT = Path(__file__).parent.parent.parent.absolute()
FIXTURES = PROJECT_ROOT / "tests" / "fixtures" / "just"
# The output of just, so that it does not have to be installed. To write it again, delete it.
RECORDED = FIXTURES / "recorded.json"
# What to run with just, and with uvtask when it is not the same.
CASES = {
    "simple": None,
    "required 'a  b'": "required --target 'a  b'",
    "required": None,
    "required '$(echo x); echo y'": "required --target '$(echo x); echo y'",
    "defaults": None,
    "defaults a 'b  c'": "defaults --target a --other='b  c'",
    "d a": "d --target a",
    "empty": None,
    "empty 'a b'": "empty a b",
    "several": None,
    "several a": None,
    "rest": None,
    "rest a -b": None,
    "middle n": "middle --name n",
    "middle n a b": "middle a --name n b",
    "fallback": None,
    "fallback a b": None,
    "passes a": "passes --target a",
    "shares a": "shares --target a",
    "exported 'a b'": "exported --name 'a b'",
    "script foo a b": "script --name foo a b",
    "script bar": "script --name bar",
    "code": None,
    "braces": None,
    "positional a 'b c'": None,
    "numbered a b": "numbered --first a --second b",
    "elsewhere": None,
    "calls": None,
    "echo": None,
    "fails": None,
    "help": "run-help",
    "pre-echo": "run-pre-echo",
    "quoted 'a  b$x'": "quoted --value 'a  b$x'",
    "twice": None,
}
DIFFERENT = {
    # just puts the values into the command as they are, and uvtask passes them as one word.
    "required 'a  b'": "a  b a  b a  b a  b.txt\n",
    "required '$(echo x); echo y'": "{0} {0} {0} {0}.txt\n".format("$(echo x); echo y"),
    # just runs each dependency only once.
    "twice": "root\nfixed fixed fixed fixed.txt\nall x y x y\nroot\n",
}


def run(command: list[str], cwd: Path) -> tuple[str, bool]:
    env = {**os.environ, "PYTHONPATH": str(PROJECT_ROOT)}
    result = subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True, check=False, timeout=60)
    return result.stdout, result.returncode == 0


def read_recipes(directory: Path) -> dict:
    dump = subprocess.run(["just", "--dump", "--dump-format", "json"], cwd=directory, capture_output=True, check=True).stdout
    return {**json.loads(dump), "source": None}


@pytest.fixture
def project(temp_dir: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    directory = temp_dir / "test"
    (directory / "sub").mkdir(parents=True)
    shutil.copy(FIXTURES / "justfile", directory)
    (directory / "pyproject.toml").write_text('[project]\nname = "example"\n', encoding="utf-8")
    monkeypatch.chdir(directory)
    return directory


@pytest.fixture
def recorded(project: Path) -> dict:
    if not RECORDED.exists():
        outputs = {case: run(["just", *shlex.split(case)], project) for case in CASES}
        RECORDED.write_text(json.dumps({"dump": read_recipes(project), "outputs": outputs}, indent=1) + "\n", encoding="utf-8")
    return json.loads(RECORDED.read_text(encoding="utf-8"))


def migrate(recorded: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(migration, "_dump_justfile", lambda: json.dumps(recorded["dump"]).encode())
    migration.migrate("just", write=True)


@pytest.mark.skipif(shutil.which("just") is None, reason="just is not installed")
def test_recording_is_up_to_date(project: Path, recorded: dict) -> None:
    recipes, names = read_recipes(project), ("recipes", "assignments", "aliases")
    assert {name: recipes[name] for name in names} == {name: recorded["dump"][name] for name in names}
    assert {case: [*run(["just", *shlex.split(case)], project)] for case in CASES} == recorded["outputs"]


@pytest.mark.skipif(sys.platform == "win32", reason="the recipes are written for a POSIX shell")
def test_scripts_do_the_same_as_the_recipes(project: Path, recorded: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    migrate(recorded, monkeypatch)
    results = {case: [*run([sys.executable, "-m", "uvtask", *shlex.split(args or case)], project)] for case, args in CASES.items()}
    assert results == recorded["outputs"] | {case: [output, True] for case, output in DIFFERENT.items()}


def test_report(recorded: dict, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setenv("NO_COLOR", "1")
    migrate(recorded, monkeypatch)
    output = capsys.readouterr()
    assert "Added 29 scripts to [tool.run-script]" in output.out
    for line in (
        "warning: 'danger' is left out: it asks for confirmation",
        "warning: 'asks' is left out: it runs 'danger', which is left out",
        "warning: 'conditional' is left out: it has a condition that depends on something other than fixed values",
        "warning: 'brace' is left out: it has text in braces that uvtask would take for one of its arguments or variables",
        "warning: 'ruby' is left out: it is a script for 'ruby'; move it to a file and run that",
        "note: 'default' is not needed, because `uvtask` on its own lists the scripts",
        "note: 'help' is now 'run-help', because 'help' is reserved in uvtask",
        "note: 'pre-echo' is now 'run-pre-echo', because 'pre-echo' would run as a hook in uvtask",
        "note: 'twice' runs 'echo' more than once; just runs each dependency once",
    ):
        assert line in output.err.splitlines()
