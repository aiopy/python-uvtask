import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests.functional.test_cli_behavior import run_uvtask, write

SHOW = "import json, sys; print(json.dumps(sys.argv[1:]))"
HOSTILE = [
    "two  words",
    "",
    "; echo PWNED",
    "&& echo PWNED",
    "$(echo PWNED)",
    "`echo PWNED`",
    '" & echo PWNED & "',
    "' ; echo PWNED ; '",
    "%PATH% ^& echo PWNED",
    "!PATH!",
    "$HOME ${HOME} *",
    'back\\slash \\" end\\',
    "{other} {{env}}",
    "ñ 日本",
]
posix_only = pytest.mark.skipif(sys.platform == "win32", reason="uses the syntax of sh")


def project(directory: Path, scripts: str) -> Path:
    (directory / "show.py").write_text(SHOW)
    python = sys.executable.replace("\\", "/")
    return write(directory, scripts.replace("SHOW", f"{python} show.py"))


def lines(result: subprocess.CompletedProcess[str]) -> list[list[str]]:
    assert result.returncode == 0, result.stderr
    return [json.loads(line) for line in result.stdout.splitlines()]


DEPLOY = """[tool.run-script.deploy]
command = "SHOW {env} --tag={tag} '{env}'"
args = { env = { choices = ["staging", "prod"], description = "Where" }, tag = "latest" }
"""


class TestNamedArguments:
    @pytest.mark.parametrize("args", [["--env", "prod"], ["--env=prod"], ["--env", "staging", "--env", "prod"]])
    def test_values_and_defaults(self, temp_dir: Path, args: list[str]) -> None:
        [[env, tag, _]] = lines(run_uvtask(project(temp_dir, DEPLOY), "deploy", *args))
        assert (env, tag) == ("prod", "--tag=latest")

    def test_other_arguments_are_forwarded(self, temp_dir: Path) -> None:
        directory = project(temp_dir, '[tool.run-script]\nt = { command = "SHOW {k}", args = { k = "a" } }')
        assert lines(run_uvtask(directory, "t", "-x", "--k", "b", "--kk", "y z", "--", "--k", "c")) == [["b", "-x", "--kk", "y z", "--", "--k", "c"]]

    @pytest.mark.parametrize(
        ("args", "message"),
        [
            ([], "'deploy' needs --env"),
            (["--env"], "--env needs a value"),
            (["--env", "--tag", "v1"], "--env needs a value"),
            (["--env", "dev"], "'dev' is not a valid --env for 'deploy'; choose one of: staging, prod"),
        ],
    )
    def test_wrong_arguments_run_nothing(self, temp_dir: Path, args: list[str], message: str) -> None:
        result = run_uvtask(project(temp_dir, DEPLOY + '[tool.run-script]\npre-deploy = "echo HOOK"\n'), "deploy", *args)
        assert result.returncode == 1
        assert message in result.stderr
        assert "Traceback" not in result.stderr
        assert result.stdout == ""

    def test_reach_hooks_and_referenced_scripts_that_declare_them(self, temp_dir: Path) -> None:
        directory = project(
            temp_dir,
            """[tool.run-script]
release = { command = ["middle", "SHOW release {env}"], args = { env = "a" } }
pre-release = { command = "SHOW hook {env}", args = { env = {} } }
middle = ["push", "other"]
push = { command = "SHOW push {env}", args = { env = "default" } }
post-push = { command = "SHOW post {env}", args = { env = {} } }
other = "SHOW {env}"
""",
        )
        assert lines(run_uvtask(directory, "release", "--env", "b", "-x")) == [
            ["hook", "b"],
            ["push", "b", "-x"],
            ["post", "b"],
            ["{env}", "-x"],
            ["release", "b", "-x"],
        ]
        assert lines(run_uvtask(directory, "push")) == [["push", "default"], ["post", "default"]]
        assert lines(run_uvtask(directory, "middle", "--env", "c"))[:2] == [["push", "c"], ["post", "c"]]

    @pytest.mark.parametrize("value", HOSTILE)
    @pytest.mark.parametrize("template", ["SHOW {v} end", 'SHOW \\"{v}\\" end', 'SHOW \\"<{v}>\\" --v={v} end'])
    def test_values_are_never_commands(self, temp_dir: Path, template: str, value: str) -> None:
        directory = project(temp_dir, f'[tool.run-script]\nt = {{ command = "{template}", args = {{ v = {{}} }} }}')
        expected = [f"<{value}>", f"--v={value}", "end"] if "<" in template else [value, "end"]
        assert lines(run_uvtask(directory, "t", f"--v={value}")) == [expected]

    @posix_only
    @pytest.mark.parametrize("value", [*HOSTILE, "line\nbreak; echo PWNED"])
    @pytest.mark.parametrize(
        "template",
        [
            "SHOW '{v}'",
            'SHOW "$(printf %s "{v}")"',
            "SHOW `printf %s \"{v}\"`",
            "# don't\nSHOW {v}",
            "(SHOW \\\" {v})",
            "cat <<END\n{v}\nEND",
            "cat <<END\n'{v}\nEND",
            'SHOW "$(echo {v})"',
        ],
    )
    def test_values_are_never_commands_in_sh(self, temp_dir: Path, template: str, value: str) -> None:
        directory = project(temp_dir, f"[tool.run-script.t]\ncommand = '''{template}'''\nargs = {{ v = {{}} }}")
        result = run_uvtask(directory, "t", f"--v={value}")
        assert result.returncode == 0, result.stderr
        # If the value ran as a command, its "echo" would be gone.
        assert result.stdout.count("echo") == value.count("echo")
        if "'{v}'" in template or "don't" in template:
            assert lines(result) == [[value]]

    def test_in_parallel(self, temp_dir: Path) -> None:
        directory = project(temp_dir, '[tool.run-script]\nt = { command = ["SHOW {v}", "SHOW {v}"], parallel = true, args = { v = "a b" } }')
        assert run_uvtask(directory, "t").stdout.count('["a b"]') == 2

    def test_help(self, temp_dir: Path) -> None:
        output = run_uvtask(project(temp_dir, DEPLOY), "help", "deploy").stdout
        assert "  --env  Where [required; possible values: staging, prod]\n" in output
        assert "  --tag  [default: latest]\n" in output

    @pytest.mark.parametrize(
        ("current", "words", "expected"),
        [
            ("-", ["deploy"], ["--env\tWhere", "--tag\t"]),
            ("", ["deploy", "--env"], ["staging\t", "prod\t"]),
            ("", ["deploy", "--tag"], []),
            ("", ["deploy"], []),
            ("-", ["deploy", "--"], []),
        ],
    )
    def test_completion(self, temp_dir: Path, current: str, words: list[str], expected: list[str]) -> None:
        assert run_uvtask(project(temp_dir, DEPLOY), f"--complete={current}", *words).stdout.splitlines() == expected


class TestVariables:
    def test_are_part_of_the_command(self, temp_dir: Path) -> None:
        directory = project(
            temp_dir,
            """[tool.uvtask.vars]
paths = "src tests"
env = "variable"
[tool.run-script]
lint = "SHOW {paths} {env}"
deploy = { command = "SHOW {paths} {env}", args = { env = "argument" } }
""",
        )
        assert lines(run_uvtask(directory, "lint", "-x")) == [["src", "tests", "variable", "-x"]]
        assert lines(run_uvtask(directory, "deploy")) == [["src", "tests", "argument"]]

    def test_help_shows_their_values(self, temp_dir: Path) -> None:
        directory = project(temp_dir, '[tool.uvtask]\nvars = { a = "echo b", c = "d" }\n[tool.run-script]\nt = { command = "{a} {c}", args = { c = "" } }')
        assert "  echo b {c}\n" in run_uvtask(directory, "help", "t").stdout

    def test_their_quotes_count_for_the_arguments(self, temp_dir: Path) -> None:
        directory = project(temp_dir, """[tool.uvtask]\nvars = { q = '"' }\n[tool.run-script]\nt = { command = "SHOW {q}{v}{q}", args = { v = {} } }""")
        assert lines(run_uvtask(directory, "t", "--v", "a & echo PWNED")) == [["a & echo PWNED"]]

    def test_other_braces_stay(self, temp_dir: Path) -> None:
        directory = project(temp_dir, '[tool.uvtask]\nvars = { a = "1" }\n[tool.run-script]\nt = "SHOW {a} {{a}} {b} {} {a,b}x"')
        [[first, second, third, fourth, *_]] = lines(run_uvtask(directory, "t"))
        assert (first, second, third, fourth) == ("1", "{{a}}", "{b}", "{}")

    @posix_only
    def test_shell_variables_stay(self, temp_dir: Path) -> None:
        directory = project(temp_dir, '[tool.uvtask]\nvars = { A = "1" }\n[tool.run-script]\nt = "A=2; SHOW ${A} $A {A}"')
        assert lines(run_uvtask(directory, "t")) == [["2", "2", "1"]]


@pytest.mark.parametrize(
    "scripts",
    [
        '[tool.run-script]\nt = { command = "x", args = ["a"] }',
        '[tool.run-script]\nt = { command = "x", args = { a = 1 } }',
        '[tool.run-script]\nt = { command = "x", args = { "a b" = "" } }',
        '[tool.run-script]\nt = { command = "x", args = { a = { defualt = "" } } }',
        '[tool.run-script]\nt = { command = "x", args = { a = { default = 1 } } }',
        '[tool.run-script]\nt = { command = "x", args = { a = { choices = "b" } } }',
        '[tool.run-script]\nt = { command = "x", args = { a = { choices = ["b"], default = "c" } } }',
        '[tool.uvtask]\nvars = "x"\n[tool.run-script]\nt = "x"',
        '[tool.uvtask.vars]\na = 1\n[tool.run-script]\nt = "x"',
        '[tool.uvtask.vars]\n"a b" = ""\n[tool.run-script]\nt = "x"',
    ],
)
def test_wrong_values_are_config_errors(temp_dir: Path, scripts: str) -> None:
    result = run_uvtask(write(temp_dir, scripts), "t")
    assert result.returncode == 1
    assert "error: invalid pyproject.toml: " in result.stderr
