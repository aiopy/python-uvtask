import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from uvtask.completion import SHELL_SCRIPTS

PROJECT_ROOT = Path(__file__).parent.parent.parent.absolute()
SCRIPTS = """[tool.run-script]
lint = { command = "echo", description = "Check  the\\ncode" }
pre-lint = "echo"
"static:types" = "echo"
"static:linter" = "echo"
"$(touch pwned)" = "echo"
"bad\\nname" = "echo"
"""


def write(directory: Path) -> Path:
    (directory / "pyproject.toml").write_text(SCRIPTS, encoding="utf-8")
    (directory / "file.txt").touch()
    return directory


def run(command: list[str], cwd: Path) -> str:
    env = {**os.environ, "PYTHONPATH": str(PROJECT_ROOT), "PYTHONUTF8": "1", "TERM": "xterm", "UVTASK_PYTHON": sys.executable}
    return subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", check=False, timeout=60).stdout


def uvtask(cwd: Path, *args: str) -> list[str]:
    return run([sys.executable, "-m", "uvtask", *args], cwd).splitlines()


def find_shell(name: str) -> str:
    # On Windows, bash is the one of WSL, which has no access to this Python.
    path = None if sys.platform == "win32" and name != "pwsh" else shutil.which(name)
    if path is None:
        pytest.skip(f"{name} is not installed")
    return path


class TestCandidates:
    COMMANDS = ("lint\tCheck the code", "static:types\t", "static:linter\t", "$(touch pwned)\t")
    HELP = "help\tDisplay documentation for a command"

    @pytest.mark.parametrize(
        ("current", "words", "expected"),
        [
            ("", [], [*COMMANDS, HELP]),
            ("", ["-q", "--color", "never"], [*COMMANDS, HELP]),
            ("", ["help"], [*COMMANDS]),
            ("", ["help", "lint"], []),
            ("", ["lint"], []),
            ("-", ["lint"], []),
            ("", ["--color"], ["auto\t", "always\t", "never\t"]),
            ("", ["--completion"], [f"{shell}\t" for shell in SHELL_SCRIPTS]),
            ("", ["--migrate"], ["just\t"]),
        ],
    )
    def test_depend_on_the_words_before(self, temp_dir: Path, current: str, words: list[str], expected: list[str]) -> None:
        assert uvtask(write(temp_dir), f"--complete={current}", *words) == expected

    def test_options(self, temp_dir: Path) -> None:
        options = [line.split("\t")[0] for line in uvtask(write(temp_dir), "--complete=-")]
        assert {"-q", "--quiet", "--no-hooks", "--completion", "--version"} <= set(options)

    @pytest.mark.parametrize("content", [None, "broken = ", "[tool]\nrun-script = 1"])
    def test_problems_stay_silent(self, temp_dir: Path, content: str | None) -> None:
        if content is not None:
            (temp_dir / "pyproject.toml").write_text(content)
        assert uvtask(temp_dir, "--complete=") == [self.HELP]


class TestShells:
    def test_unknown_shell(self, temp_dir: Path) -> None:
        assert uvtask(temp_dir, "--completion", "tcsh") == []

    @pytest.mark.parametrize(
        ("line", "expected"),
        [
            ("uvtask li", ["lint"]),
            ("uvtask static:t", ["types"]),
            ("uvtask -q help l", ["lint"]),
            ("uvtask $", ["\\$\\(touch\\ pwned\\)"]),
            ("uvtask lint ", []),
        ],
    )
    def test_bash(self, temp_dir: Path, line: str, expected: list[str]) -> None:
        code = (
            'uvtask() { "$UVTASK_PYTHON" -m uvtask "$@"; }; eval "$(uvtask --completion bash)"\n'
            'COMP_LINE="$1"; COMP_POINT=${#1}; _uvtask; for reply in ${COMPREPLY[@]+"${COMPREPLY[@]}"}; do echo "$reply"; done'
        )
        assert run([find_shell("bash"), "-c", code, "bash", line], write(temp_dir)).splitlines() == expected
        assert not (temp_dir / "pwned").exists()

    @pytest.mark.parametrize(
        ("line", "expected"), [("uvtask li", ["lint\tCheck the code"]), ("uvtask static:t", ["static:types"]), ("uvtask lint fi", ["file.txt"])]
    )
    def test_fish(self, temp_dir: Path, line: str, expected: list[str]) -> None:
        code = 'function uvtask; $UVTASK_PYTHON -m uvtask $argv; end; uvtask --completion fish | source; complete -C "$argv[1]"'
        assert run([find_shell("fish"), "--no-config", "-c", code, line], write(temp_dir)).splitlines() == expected
        assert not (temp_dir / "pwned").exists()

    @pytest.mark.parametrize(("line", "expected"), [("uvtask li", "lint"), ("uvtask static:t", "static:types"), ("uvtask lint fi", "file.txt")])
    def test_zsh(self, temp_dir: Path, line: str, expected: str) -> None:
        # Completion only works in an interactive shell, so this types into one.
        (write(temp_dir) / "setup.zsh").write_text(
            "PS1=; autoload -Uz compinit; compinit -D -u\n"
            'uvtask() { "$UVTASK_PYTHON" -m uvtask "$@" }\n'
            'eval "$(uvtask --completion zsh)"\n'
            'show() { print -r -- "<<$BUFFER>>"; exit }; zle -N show; bindkey "^X" show\n'
            "print READY\n"
        )
        code = (
            "zmodload zsh/zpty; zpty shell zsh -f -i; zpty -w shell 'source ./setup.zsh'\n"
            "zpty -r shell output $'*READY\\r*'; zpty -n -w shell \"$1\"$'\\t\\x18'; zpty -r shell output '*<<*>>*'; print -r -- $output"
        )
        output = run([find_shell("zsh"), "-f", "-c", code, "zsh", line], temp_dir)
        assert output.split("<<")[-1].split(">>")[0].split() == [*line.split()[:-1], expected]

    @pytest.mark.parametrize(
        ("line", "expected"),
        [
            ("uvtask li", ["lint"]),
            ("uvtask static:", ["static:types", "static:linter"]),
            ("uvtask help l", ["lint"]),
            ("uvtask --color ", ["auto", "always", "never"]),
        ],
    )
    def test_powershell(self, temp_dir: Path, line: str, expected: list[str]) -> None:
        quoted = line.replace("'", "''")
        code = (
            "function uvtask { & $env:UVTASK_PYTHON -m uvtask @args }; uvtask --completion powershell | Out-String | Invoke-Expression; "
            f"(TabExpansion2 '{quoted}' {len(line)}).CompletionMatches | ForEach-Object {{ $_.CompletionText }}"
        )
        output = run([find_shell("pwsh"), "-NoProfile", "-NonInteractive", "-Command", code], write(temp_dir)).splitlines()
        assert output == expected
        assert not (temp_dir / "pwned").exists()
