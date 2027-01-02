import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).parent.parent.parent.absolute()
DEPLOY = '[tool.run-script]\ndeploy = "echo DEPLOYED"\n'
ESC = "\x1b"


def run_uvtask(cwd: Path, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
    base = {key: value for key, value in os.environ.items() if key not in ("NO_COLOR", "FORCE_COLOR")}
    return subprocess.run(
        [sys.executable, "-m", "uvtask", *args],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=cwd,
        env={**base, "PYTHONPATH": str(PROJECT_ROOT), "PYTHONUTF8": "1", **env},
    )


def write(directory: Path, content: str) -> Path:
    (directory / "pyproject.toml").write_text(content, encoding="utf-8")
    return directory


class TestCommandSelection:
    @pytest.mark.parametrize("option", ["--help", "-h", "-qh", "--version", "-V"])
    def test_info_options_do_not_run_the_command(self, temp_dir: Path, option: str) -> None:
        result = run_uvtask(write(temp_dir, DEPLOY), option, "deploy")
        assert result.returncode == 0
        assert "DEPLOYED" not in result.stdout
        assert "uvtask" in result.stdout

    @pytest.mark.parametrize("args", [["tset", "deploy"], ["--dry-run", "deploy"], ["--no-hook", "deploy"], ["--color=bogus", "deploy"]])
    def test_unknown_token_does_not_run_a_later_command(self, temp_dir: Path, args: list[str]) -> None:
        result = run_uvtask(write(temp_dir, DEPLOY), *args)
        assert result.returncode != 0
        assert "DEPLOYED" not in result.stdout

    def test_typo_is_reported_with_a_suggestion(self, temp_dir: Path) -> None:
        result = run_uvtask(write(temp_dir, DEPLOY), "deplyo", "deploy")
        assert "unrecognized subcommand 'deplyo'" in result.stderr
        assert "'deploy'" in result.stderr

    def test_invalid_color_is_not_reported_as_a_subcommand(self, temp_dir: Path) -> None:
        result = run_uvtask(write(temp_dir, DEPLOY), "--color", "bogus", "deploy")
        assert "argument --color" in result.stderr
        assert "subcommand" not in result.stderr

    def test_options_after_the_command_are_forwarded(self, temp_dir: Path) -> None:
        result = run_uvtask(write(temp_dir, DEPLOY), "deploy", "--help", "-qq")
        assert result.stdout == "DEPLOYED --help -qq\n"

    def test_bundled_quiet_and_verbose(self, temp_dir: Path) -> None:
        write(temp_dir, '[tool.run-script]\nnoisy = "echo out; echo err >&2"\n')
        quiet = run_uvtask(temp_dir, "-qq", "noisy")
        assert (quiet.returncode, quiet.stdout, quiet.stderr) == (0, "", "")
        assert "Exit code: 0" in run_uvtask(temp_dir, "-vv", "noisy").stderr
        mixed = run_uvtask(temp_dir, "-qv", "noisy")
        assert mixed.stdout == ""
        assert "Exit code: 0" in mixed.stderr


class TestForwardedArguments:
    @pytest.mark.skipif(sys.platform == "win32", reason="cmd.exe has no multiline commands, see TestWindows")
    def test_arguments_stay_on_the_last_line_of_a_multiline_script(self, temp_dir: Path) -> None:
        write(temp_dir, '[tool.run-script]\ndeploy = """\necho first\necho last\n"""\n')
        result = run_uvtask(temp_dir, "deploy", "echo", "INJECTED")
        assert result.stdout.splitlines() == ["first", "last echo INJECTED"]


@pytest.mark.skipif(sys.platform != "win32", reason="cmd.exe only")
class TestWindows:
    ARGS = (
        "plain",
        "two words",
        "",
        "R&D",
        "x|y",
        "a>b.out",
        "a^b",
        "(x)",
        "hi!",
        "50%",
        "%OS%",
        'say "hi"',
        '"R&D',
        'a" & "b',
        "C:\\my dir\\",
        '{"a": "b&c"}',
    )

    @pytest.mark.parametrize("program", [f'"{sys.executable}" show.py', "show.cmd"])
    def test_arguments_arrive_unchanged(self, temp_dir: Path, program: str) -> None:
        (temp_dir / "show.py").write_text("import json, sys\nprint(json.dumps(sys.argv[1:]))\n")
        (temp_dir / "show.cmd").write_text(f'@"{sys.executable}" show.py %*\n')
        write(temp_dir, f"[tool.run-script]\nshow = '{program}'\n")
        for args in (*((arg,) for arg in self.ARGS), self.ARGS):
            result = run_uvtask(temp_dir, "show", *args)
            assert (result.returncode, result.stderr) == (0, ""), args
            assert json.loads(result.stdout) == list(args)

    def test_line_breaks_in_an_argument_are_an_error(self, temp_dir: Path) -> None:
        result = run_uvtask(write(temp_dir, DEPLOY), "deploy", "a\nb")
        assert (result.returncode, result.stdout) == (1, "")
        assert "line breaks are not supported on Windows" in result.stderr

    def test_multiline_script_is_an_error(self, temp_dir: Path) -> None:
        write(temp_dir, '[tool.run-script]\ndeploy = """\necho first\necho last\n"""\n')
        result = run_uvtask(temp_dir, "deploy")
        assert (result.returncode, result.stdout) == (1, "")
        assert "'deploy' has a multiline command" in result.stderr


class TestReferencesAndHooks:
    def test_script_named_after_its_program(self, temp_dir: Path) -> None:
        write(temp_dir, '[tool.run-script]\necho = "echo"\npre-echo = "echo pre"\nall = ["echo"]\n')
        assert run_uvtask(temp_dir, "echo", "hi").stdout.splitlines() == ["pre", "hi"]
        assert run_uvtask(temp_dir, "all", "hi").stdout.splitlines() == ["pre", "hi"]

    @pytest.mark.parametrize("hook", ['["lint"]', '"lint"'])
    def test_hooks_resolve_script_names(self, temp_dir: Path, hook: str) -> None:
        write(temp_dir, f'[tool.run-script]\nlint = "echo LINT"\npre-test = {hook}\ntest = "echo TEST"\n')
        assert run_uvtask(temp_dir, "test", "arg").stdout.splitlines() == ["LINT", "TEST arg"]

    def test_hook_that_references_its_own_command_is_circular(self, temp_dir: Path) -> None:
        write(temp_dir, '[tool.run-script]\npre-test = ["test"]\ntest = "echo TEST"\n')
        result = run_uvtask(temp_dir, "test")
        assert result.returncode == 1
        assert "Circular reference" in result.stderr

    def test_referenced_scripts_run_their_hooks(self, temp_dir: Path) -> None:
        write(temp_dir, '[tool.run-script]\npre-build = "echo PRE"\nbuild = "echo BUILD"\npost-build = "echo POST"\nall = ["build", "echo END"]\n')
        assert run_uvtask(temp_dir, "all", "arg").stdout.splitlines() == ["PRE", "BUILD arg", "POST", "END arg"]
        assert run_uvtask(temp_dir, "--no-hooks", "all").stdout.splitlines() == ["BUILD", "END"]

    def test_failing_nested_pre_hook_stops_the_pipeline(self, temp_dir: Path) -> None:
        write(temp_dir, '[tool.run-script]\npre-build = "exit 3"\nbuild = "echo BUILD"\nall = ["build", "echo END"]\n')
        result = run_uvtask(temp_dir, "all")
        assert (result.returncode, result.stdout) == (3, "")

    def test_nested_post_hook_runs_after_a_failure(self, temp_dir: Path) -> None:
        write(temp_dir, '[tool.run-script]\nbuild = "exit 4"\npost-build = "echo POST"\nall = ["build", "echo END"]\n')
        result = run_uvtask(temp_dir, "all")
        assert (result.returncode, result.stdout) == (4, "POST\n")


class TestProjectDiscovery:
    def test_runs_from_the_closest_project_root(self, temp_dir: Path) -> None:
        write(temp_dir, f"[tool.run-script]\nwhere = '\"{sys.executable}\" -c \"import os; print(os.getcwd())\"'\n")
        nested = temp_dir / "a" / "b"
        nested.mkdir(parents=True)
        result = run_uvtask(nested, "where")
        assert result.returncode == 0
        assert Path(result.stdout.strip()).resolve() == temp_dir.resolve()

    def test_help_and_version_work_without_a_project(self, temp_dir: Path) -> None:
        assert run_uvtask(temp_dir, "--version").stdout.startswith("uvtask ")
        result = run_uvtask(temp_dir, "--help")
        assert result.returncode == 0
        assert "Usage:" in result.stdout

    @pytest.mark.parametrize("content", ['tool = "x"', '[tool]\nuvtask = "x"', '[tool]\nrun-script = "x"', '[tool.uvtask]\nrun-script = ["a"]'])
    def test_wrong_section_type_is_a_config_error(self, temp_dir: Path, content: str) -> None:
        result = run_uvtask(write(temp_dir, content), "test")
        assert result.returncode == 1
        assert "must be a table" in result.stderr
        assert "Traceback" not in result.stderr


class TestUnknownKeys:
    SCRIPTS = (
        "[tool.run-script]\n"
        'lint = { command = "echo lint", descripton = "Check the code" }\n'
        'pre-lint = { command = "echo pre", timeout = 5 }\n'
        'build = { command = "echo build", zzz = 1 }\n'
        'all = ["lint"]\n'
    )

    def test_only_the_scripts_that_run_are_reported(self, temp_dir: Path) -> None:
        result = run_uvtask(write(temp_dir, self.SCRIPTS), "all")
        assert (result.returncode, result.stdout.split()) == (0, ["pre", "lint"])
        assert result.stderr.splitlines() == [
            "warning: ignoring unknown key 'descripton' in script 'lint'; did you mean 'description'?",
            "warning: ignoring unknown key 'timeout' in script 'pre-lint'",
        ]

    def test_general_help_reports_all_of_them(self, temp_dir: Path) -> None:
        write(temp_dir, self.SCRIPTS)
        assert run_uvtask(temp_dir, "--help").stderr.count("warning:") == 3
        assert run_uvtask(temp_dir, "help").stderr.count("warning:") == 3
        assert run_uvtask(temp_dir, "help", "build").stderr.count("warning:") == 1

    def test_double_quiet_hides_them(self, temp_dir: Path) -> None:
        assert run_uvtask(write(temp_dir, self.SCRIPTS), "-qq", "all").stderr == ""


class TestEnvAndCwd:
    SHOW = f"'\"{sys.executable}\" -c \"import os; print(os.path.basename(os.getcwd()), os.getenv(chr(65)), os.getenv(chr(66)))\"'"

    def show(self, directory: Path, scripts: str, *args: str, **env: str) -> list[str]:
        for name in ("one", "two"):
            (directory / name).mkdir()
        result = run_uvtask(write(directory, f"[tool.run-script]\n{scripts.replace('SHOW', self.SHOW)}"), *args, **env)
        assert (result.returncode, result.stderr) == (0, "")
        return result.stdout.splitlines()

    @pytest.mark.parametrize("options", [[], ["-q", "--no-hooks"]])
    def test_apply_to_the_command(self, temp_dir: Path, options: list[str]) -> None:
        lines = self.show(temp_dir, 'a = { command = SHOW, env = { A = "$B x" }, cwd = "one" }\n', *options, "a", A="outside", B="kept")
        assert lines == ([] if "-q" in options else ["one $B x kept"])

    def test_reach_hooks_and_referenced_scripts_that_set_no_other(self, temp_dir: Path) -> None:
        scripts = (
            'all = { command = ["a", "b"], env = { A = "all", B = "all" }, cwd = "one" }\n'
            "a = SHOW\n"
            'b = { command = [SHOW], env = { A = "b" }, cwd = "two" }\n'
            "pre-b = SHOW\n"
            'post-b = { command = SHOW, env = { B = "post" } }\n'
        )
        assert self.show(temp_dir, scripts, "all") == ["one all all", "two b all", "two b all", "two b post"]

    def test_do_not_leak_into_the_next_command(self, temp_dir: Path) -> None:
        scripts = 'all = ["a", "b"]\na = { command = SHOW, env = { A = "a" }, cwd = "one" }\nb = SHOW\n'
        assert self.show(temp_dir, scripts, "all") == ["one a None", f"{temp_dir.name} None None"]

    def test_missing_directory(self, temp_dir: Path) -> None:
        result = run_uvtask(write(temp_dir, '[tool.run-script]\na = { command = "echo RUN", cwd = "nope" }\n'), "a")
        assert (result.returncode, result.stdout, result.stderr) == (1, "", "error: 'nope' is not a directory\n")

    @pytest.mark.parametrize("option", ['env = "A=1"', "env = { A = 1 }", 'env = { "A=B" = "1" }', "cwd = 1", 'cwd = ""'])
    def test_wrong_values_are_config_errors(self, temp_dir: Path, option: str) -> None:
        result = run_uvtask(write(temp_dir, f'[tool.run-script]\na = {{ command = "echo RUN", {option} }}\n'), "a")
        assert (result.returncode, result.stdout) == (1, "")
        assert "Invalid script value for 'a'" in result.stderr


class TestFailureMessages:
    def test_names_the_script_that_failed(self, temp_dir: Path) -> None:
        write(temp_dir, '[tool.run-script]\nlint = "exit 3"\ncheck = ["lint", "echo END"]\n')
        result = run_uvtask(temp_dir, "check")
        assert (result.returncode, result.stdout) == (3, "")
        assert result.stderr.splitlines()[-1] == "error: 'lint' failed with exit code 3: exit 3"
        assert run_uvtask(temp_dir, "-qq", "check").stderr == ""

    def test_names_the_hook_that_failed(self, temp_dir: Path) -> None:
        write(temp_dir, '[tool.run-script]\npre-build = "exit 4"\nbuild = "echo BUILD"\n')
        result = run_uvtask(temp_dir, "build")
        assert (result.returncode, result.stdout) == (4, "")
        assert result.stderr == "error: 'pre-build' failed with exit code 4: exit 4\n"

    def test_a_single_command_reports_its_own_errors(self, temp_dir: Path) -> None:
        result = run_uvtask(write(temp_dir, '[tool.run-script]\nlint = "exit 3"\n'), "lint")
        assert (result.returncode, result.stderr) == (3, "")


class TestCommandHelp:
    def test_shows_what_the_script_runs(self, temp_dir: Path) -> None:
        write(temp_dir, '[tool.run-script]\nlint = "ruff check ."\ncheck = { command = ["lint", "pytest"], description = "Check it" }\n')
        assert "Command:\n  ruff check .\n" in run_uvtask(temp_dir, "help", "lint").stdout
        result = run_uvtask(temp_dir, "help", "check")
        assert result.stdout.startswith("Check it\n\nCommands:\n  lint\n  pytest\n\nUsage: uvtask [OPTIONS] check [ARGS]...\n")


class TestOutput:
    def test_percent_sign_in_description(self, temp_dir: Path) -> None:
        write(temp_dir, '[tool.run-script]\ncov = { command = "echo hi", description = "50% done, need 100% coverage" }\n')
        assert run_uvtask(temp_dir, "cov").stdout == "hi\n"
        assert "50% done, need 100% coverage" in run_uvtask(temp_dir, "--help").stdout
        assert "50% done, need 100% coverage" in run_uvtask(temp_dir, "help", "cov").stdout

    def test_c1_and_bidi_characters_are_removed(self, temp_dir: Path) -> None:
        write(temp_dir, '[tool.run-script]\n"x\\u009b" = { command = "echo", description = "a\\u009b31m\\u202eb" }\n')
        for args in (["--help"], ["help", "x\u009b"]):
            result = run_uvtask(temp_dir, *args)
            assert "a31mb" in result.stdout
            assert "\u009b" not in result.stdout

    def test_color_environment_variables(self, temp_dir: Path) -> None:
        write(temp_dir, DEPLOY)
        assert ESC not in run_uvtask(temp_dir, "nope", FORCE_COLOR="0").stderr
        assert ESC in run_uvtask(temp_dir, "nope", FORCE_COLOR="1").stderr
        assert ESC not in run_uvtask(temp_dir, "nope", FORCE_COLOR="1", NO_COLOR="1").stderr
        assert ESC in run_uvtask(temp_dir, "nope", FORCE_COLOR="1", NO_COLOR="").stderr


@pytest.mark.skipif(os.name != "posix", reason="Windows cannot replace the process")
class TestLastCommand:
    def run_pid(self, directory: Path, scripts: str, *args: str) -> bool:
        """Whether the command ran in the process that was started as uvtask."""
        write(directory, f"[tool.run-script]\n{scripts}")
        code = f"import os, sys; print(os.getpid(), flush=True); os.execv(sys.executable, [sys.executable, '-m', 'uvtask', *{list(args)!r}])"
        env = {**os.environ, "PYTHONPATH": str(PROJECT_ROOT)}
        result = subprocess.run([sys.executable, "-c", code], cwd=directory, env=env, capture_output=True, text=True, check=True)
        parent, *_, child = result.stdout.split()
        return parent == child

    def test_takes_over_the_process(self, temp_dir: Path) -> None:
        assert self.run_pid(temp_dir, "pre-pid = 'echo pre'\npid = ['echo first', 'echo $$']\n", "pid")

    @pytest.mark.parametrize("args", [["-v", "pid"], ["-q", "-v", "pid"]])
    def test_verbose_waits_for_the_command(self, temp_dir: Path, args: list[str]) -> None:
        write(temp_dir, "[tool.run-script]\npid = 'exit 3'\n")
        result = run_uvtask(temp_dir, *args)
        assert result.returncode == 3
        assert "Final exit code: 3" in result.stderr

    def test_post_hook_still_runs(self, temp_dir: Path) -> None:
        write(temp_dir, "[tool.run-script]\na = 'echo main; exit 3'\npost-a = 'echo post'\n")
        result = run_uvtask(temp_dir, "a")
        assert (result.returncode, result.stdout.split()) == (3, ["main", "post"])

    def test_hooks_of_a_referenced_script_still_run(self, temp_dir: Path) -> None:
        write(temp_dir, "[tool.run-script]\nall = ['a']\na = 'echo main'\npost-a = 'echo post'\n")
        assert run_uvtask(temp_dir, "all").stdout.split() == ["main", "post"]

    def test_broken_pipe_stops_the_command(self, temp_dir: Path) -> None:
        write(temp_dir, "[tool.run-script]\na = 'yes | head -n 1'\n")
        result = run_uvtask(temp_dir, "a")
        assert (result.stdout, result.stderr) == ("y\n", "")

    def test_other_descriptors_are_not_inherited(self, temp_dir: Path) -> None:
        write(temp_dir, "[tool.run-script]\na = '(echo leak >&9) 2>/dev/null || echo closed'\n")
        env = {**os.environ, "PYTHONPATH": str(PROJECT_ROOT)}
        command = ["/bin/sh", "-c", 'exec 9>leaked; exec "$0" -m uvtask a', sys.executable]
        result = subprocess.run(command, cwd=temp_dir, env=env, capture_output=True, text=True, check=True)
        assert result.stdout == "closed\n"

    @pytest.mark.parametrize("options", [[], ["-q"]])
    def test_killed_command_reports_its_signal(self, temp_dir: Path, options: list[str]) -> None:
        write(temp_dir, "[tool.run-script]\na = 'kill -9 $$'\n")
        assert run_uvtask(temp_dir, *options, "a").returncode in (-9, 128 + 9)


class TestStartup:
    def test_running_a_script_does_not_load_slow_modules(self, temp_dir: Path) -> None:
        write(temp_dir, '[tool.run-script]\nnoop = "exit 0"\n')
        code = (
            "import os, sys; sys.argv = ['uvtask', 'noop']\n"
            "slow = ['argparse', 'importlib.metadata', *(['subprocess'] if os.name == 'posix' else [])]\n"
            "report = lambda *args: sys.exit(print([m for m in slow if m in sys.modules]))\n"
            "os.execv = report\n"
            "from uvtask.cli import main\n"
            "try: main()\n"
            "except SystemExit:\n"
            "    if os.name != 'posix': report()\n"
        )
        result = subprocess.run([sys.executable, "-c", code], cwd=temp_dir, capture_output=True, text=True, check=False)
        assert result.stdout.strip() == "[]", result.stderr
