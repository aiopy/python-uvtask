import json
import os
import signal
import subprocess
import sys
import time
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

    def test_post_hook_does_not_run_after_a_failure(self, temp_dir: Path) -> None:
        write(temp_dir, '[tool.run-script]\nbuild = "exit 4"\npost-build = "echo POST"\nall = ["build", "echo END"]\n')
        result = run_uvtask(temp_dir, "all")
        assert (result.returncode, result.stdout) == (4, "")
        result = run_uvtask(temp_dir, "build")
        assert (result.returncode, result.stdout) == (4, "")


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


class TestParallel:
    # Each one waits for the file that the other one leaves, so they only end if they run at once.
    MEET = (
        "import pathlib, sys, time\n"
        "mine, other = map(pathlib.Path, sys.argv[1:3])\n"
        "mine.touch()\n"
        "limit = time.monotonic() + 20\n"
        "while not other.exists():\n"
        "    if time.monotonic() > limit: sys.exit('alone')\n"
        "    time.sleep(0.01)\n"
        "print('out', mine)\n"
        "print('err', mine, file=sys.stderr)\n"
    )

    def write(self, directory: Path, scripts: str) -> Path:
        (directory / "meet.py").write_text(self.MEET)
        meet = f'"{sys.executable}" meet.py'
        return write(directory, f"[tool.run-script]\n{scripts.replace('MEET', meet)}")

    def test_commands_run_at_the_same_time(self, temp_dir: Path) -> None:
        self.write(temp_dir, "all = { command = ['one', 'MEET b a'], parallel = true }\none = 'MEET a b'\n")
        result = run_uvtask(temp_dir, "all")
        assert result.returncode == 0
        assert sorted(result.stdout.splitlines()) == ["all:2 | out b", "one   | out a"]
        assert sorted(result.stderr.splitlines()) == ["all:2 | err b", "one   | err a"]

    def test_lists_stay_sequential_by_default(self, temp_dir: Path) -> None:
        write(temp_dir, '[tool.run-script]\na = ["echo 1", "echo 2"]\nb = { command = ["a", "echo 3"], parallel = false }\n')
        assert run_uvtask(temp_dir, "b").stdout.splitlines() == ["1", "2", "3"]

    def test_sequences_and_hooks_keep_their_order(self, temp_dir: Path) -> None:
        scripts = (
            "[tool.run-script]\n"
            'ci = ["check", "echo end"]\n'
            'check = { command = ["lint", "types"], parallel = true }\n'
            'pre-check = "echo pre"\n'
            'post-check = "echo post"\n'
            'lint = ["echo l1", "echo l2"]\n'
            'types = "echo t1"\n'
            'pre-types = "echo t0"\n'
        )
        lines = run_uvtask(write(temp_dir, scripts), "ci").stdout.splitlines()
        assert (lines[0], lines[-2:]) == ("pre", ["post", "end"])
        assert [line for line in lines if line.startswith("lint")] == ["lint  | l1", "lint  | l2"]
        assert [line for line in lines if line.startswith("types")] == ["types | t0", "types | t1"]

    def test_nested_parallel_scripts(self, temp_dir: Path) -> None:
        scripts = "all = { command = ['inner', 'c'], parallel = true }\ninner = { command = ['a', 'b'], parallel = true }\n"
        self.write(temp_dir, scripts + "a = 'MEET a b'\nb = 'MEET b c'\nc = 'MEET c a'\n")
        result = run_uvtask(temp_dir, "all")
        assert result.returncode == 0
        assert sorted(result.stdout.splitlines()) == ["a | out a", "b | out b", "c     | out c"]

    @pytest.mark.parametrize(("value", "code"), [('"return_non_zero"', 3), ("true", 0), ('"return_zero"', 0)])
    def test_ignore_fail_lets_the_others_finish(self, temp_dir: Path, value: str, code: int) -> None:
        scripts = f"all = {{ command = ['bad', 'worse', 'good'], parallel = true, ignore_fail = {value} }}\n"
        scripts += "bad = ['exit 3', 'echo NO']\nworse = 'exit 4'\ngood = 'echo YES'\n"
        result = run_uvtask(write(temp_dir, f"[tool.run-script]\n{scripts}"), "all")
        assert (result.returncode, result.stdout) == (code, "good  | YES\n")
        assert result.stderr.splitlines() == ["error: 'bad' failed with exit code 3: exit 3", "error: 'worse' failed with exit code 4: exit 4"]

    # Counts for as long as it runs. The other one fails when it sees that it started.
    COUNT = "import pathlib, time\nfor number in range(1200):\n    pathlib.Path('count').write_text(str(number))\n    time.sleep(0.05)\n"
    FAIL = "import pathlib, sys, time\nwhile not pathlib.Path('count').exists(): time.sleep(0.01)\nsys.exit(3)\n"

    def write_count_and_fail(self, directory: Path, scripts: str) -> Path:
        (directory / "count.py").write_text(self.COUNT)
        (directory / "fail.py").write_text(self.FAIL)
        for name in ("count", "fail"):
            scripts = scripts.replace(name.upper(), f'"{sys.executable}" {name}.py')
        return write(directory, f"[tool.run-script]\n{scripts}")

    def assert_count_stopped(self, directory: Path) -> None:
        count = (directory / "count").read_text()
        time.sleep(0.5)
        assert (directory / "count").read_text() == count

    def test_a_failure_stops_the_others_and_what_they_started(self, temp_dir: Path) -> None:
        scripts = "all = { command = ['slow', 'bad', 'done'], parallel = true }\nslow = ['COUNT && echo NO', 'echo NO']\nbad = 'FAIL'\ndone = 'echo YES'\n"
        result = run_uvtask(self.write_count_and_fail(temp_dir, scripts), "all")
        self.assert_count_stopped(temp_dir)
        assert (result.returncode, result.stdout) == (3, "done | YES\n")
        assert [line.split(":")[0] for line in result.stderr.splitlines()] == ["error", "warning"]
        assert "'bad' failed with exit code 3" in result.stderr
        assert "warning: stopped 'slow' because 'bad' failed" in result.stderr

    def test_a_failure_stops_nested_parallel_scripts(self, temp_dir: Path) -> None:
        scripts = (
            "all = { command = ['inner', 'bad'], parallel = true }\nbad = 'FAIL'\n"
            "inner = { command = ['slow', 'quick'], parallel = true, ignore_fail = true }\nslow = 'COUNT'\nquick = 'exit 5'\n"
        )
        result = run_uvtask(self.write_count_and_fail(temp_dir, scripts), "all")
        self.assert_count_stopped(temp_dir)
        assert result.returncode == 3
        assert "warning: stopped 'inner' because 'bad' failed" in result.stderr

    def test_a_failure_in_a_nested_script_stays_there_if_it_is_ignored(self, temp_dir: Path) -> None:
        scripts = (
            "all = { command = ['inner', 'good'], parallel = true, ignore_fail = 'return_non_zero' }\n"
            "good = ['FAIL || echo YES', 'echo END']\n"
            "inner = { command = ['slow', 'bad'], parallel = true }\nslow = 'COUNT'\nbad = 'FAIL'\n"
        )
        result = run_uvtask(self.write_count_and_fail(temp_dir, scripts), "all")
        self.assert_count_stopped(temp_dir)
        assert (result.returncode, result.stdout) == (3, "good  | YES\ngood  | END\n")
        assert "warning: stopped 'slow' because 'bad' failed" in result.stderr

    @pytest.mark.skipif(os.name != "posix", reason="POSIX signals")
    def test_a_command_that_does_not_stop_is_killed(self, temp_dir: Path) -> None:
        self.write_count_and_fail(temp_dir, "all = { command = ['slow', 'FAIL'], parallel = true }\nslow = 'trap \"\" TERM; COUNT'\n")
        code = "import uvtask.parallel as p; p.STOP_TIMEOUT = 0.3; from uvtask.cli import main; main()"
        env = {**os.environ, "PYTHONPATH": str(PROJECT_ROOT)}
        result = subprocess.run([sys.executable, "-c", code, "all"], cwd=temp_dir, env=env, capture_output=True, text=True, check=False, timeout=20)
        self.assert_count_stopped(temp_dir)
        assert result.returncode == 3

    def test_ignore_fail_needs_parallel(self, temp_dir: Path) -> None:
        write(temp_dir, '[tool.run-script]\na = { command = "echo RUN", ignore_fail = true }\nb = { parallel = ["a"], ignore_fail = 1 }\n')
        assert "'ignore_fail' must be" in run_uvtask(temp_dir, "a").stderr
        write(temp_dir, '[tool.run-script]\na = { command = "echo RUN", ignore_fail = true }\n')
        result = run_uvtask(temp_dir, "a")
        assert (result.stdout, result.stderr) == ("RUN\n", "warning: ignoring 'ignore_fail' in script 'a', which is not parallel\n")

    def test_env_cwd_quiet_and_verbose(self, temp_dir: Path) -> None:
        show = f"'\"{sys.executable}\" -c \"import os; print(os.path.basename(os.getcwd()), os.getenv(chr(65)))\"'"
        (temp_dir / "sub").mkdir()
        write(temp_dir, f'[tool.run-script]\na = {show}\nall = {{ command = ["a"], parallel = true, cwd = "sub", env = {{ A = "x" }} }}\n')
        assert run_uvtask(temp_dir, "all").stdout == "a | sub x\n"
        assert run_uvtask(temp_dir, "-q", "all").stdout == ""
        assert "a | Exit code: 0" in run_uvtask(temp_dir, "-v", "all").stderr.splitlines()

    def test_output_without_a_final_newline_and_with_raw_bytes(self, temp_dir: Path) -> None:
        (temp_dir / "raw.py").write_text("import sys\nsys.stdout.buffer.write(bytes([255, 10, 65]))\n")
        write(temp_dir, f"[tool.run-script]\nall = {{ command = ['a'], parallel = true }}\na = '\"{sys.executable}\" raw.py'\n")
        command = [sys.executable, "-m", "uvtask", "all"]
        result = subprocess.run(command, cwd=temp_dir, env={**os.environ, "PYTHONPATH": str(PROJECT_ROOT)}, capture_output=True, check=True)
        assert result.stdout.splitlines() == [b"a | \xff", b"a | A"]

    @pytest.mark.parametrize("value", ['{ command = "echo", parallel = true }', '{ command = ["echo"], parallel = "yes" }'])
    def test_wrong_values_are_config_errors(self, temp_dir: Path, value: str) -> None:
        result = run_uvtask(write(temp_dir, f"[tool.run-script]\na = {value}\n"), "a")
        assert (result.returncode, result.stdout) == (1, "")
        assert "Invalid script value for 'a': 'parallel'" in result.stderr

    def test_help_says_so(self, temp_dir: Path) -> None:
        write(temp_dir, '[tool.run-script]\na = { command = ["echo 1", "echo 2"], parallel = true }\n')
        assert "Commands, run in parallel:\n  echo 1\n  echo 2\n" in run_uvtask(temp_dir, "help", "a").stdout

    @pytest.mark.skipif(os.name != "posix", reason="POSIX signals")
    @pytest.mark.parametrize(
        ("number", "to_group", "code"), [(signal.SIGINT, True, 130), (signal.SIGTERM, False, 143), (getattr(signal, "SIGHUP", 1), False, 129)]
    )
    def test_signals_stop_every_command(self, temp_dir: Path, number: signal.Signals, to_group: bool, code: int) -> None:
        scripts = "all = { command = ['a', 'b'], parallel = true }\na = ['echo ready; exec sleep 60', 'echo NO']\nb = 'echo ready; exec sleep 60'\n"
        write(temp_dir, f"[tool.run-script]\n{scripts}")
        env = {**os.environ, "PYTHONPATH": str(PROJECT_ROOT)}
        command = [sys.executable, "-m", "uvtask", "all"]
        with subprocess.Popen(command, cwd=temp_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True) as process:
            assert process.stdout is not None
            assert sorted(process.stdout.readline() for _ in range(2)) == ["a | ready\n", "b | ready\n"]
            (os.killpg if to_group else os.kill)(process.pid, number)
            assert process.communicate(timeout=20) == ("", "")
            assert process.returncode == code

    @pytest.mark.skipif(os.name != "posix", reason="POSIX signals")
    @pytest.mark.parametrize(("name", "code"), [("INT", 130), ("TERM", 143)])
    def test_signal_while_the_commands_start(self, temp_dir: Path, name: str, code: int) -> None:
        write(temp_dir, f"[tool.run-script]\nall = {{ command = ['kill -{name} $PPID; exec sleep 60', 'exec sleep 60'], parallel = true }}\n")
        slow_start = (
            "import threading, time\nstart = threading.Thread.start\n"
            "def slow(thread): start(thread); time.sleep(0.3)\n"
            "threading.Thread.start = slow\nfrom uvtask.cli import main\nmain()\n"
        )
        env = {**os.environ, "PYTHONPATH": str(PROJECT_ROOT)}
        result = subprocess.run([sys.executable, "-c", slow_start, "all"], cwd=temp_dir, env=env, capture_output=True, text=True, check=False, timeout=20)
        assert (result.returncode, result.stderr) == (code, "")

    @pytest.mark.skipif(os.name != "posix", reason="Needs yes and head")
    def test_closed_output_stops_the_commands(self, temp_dir: Path) -> None:
        write(temp_dir, "[tool.run-script]\nall = { command = ['yes'], parallel = true }\n")
        env = {**os.environ, "PYTHONPATH": str(PROJECT_ROOT)}
        command = ["/bin/sh", "-c", '"$0" -m uvtask all | head -n 1', sys.executable]
        result = subprocess.run(command, cwd=temp_dir, env=env, capture_output=True, text=True, check=False, timeout=20)
        assert result.stdout == "all:1 | y\n"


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
        write(temp_dir, "[tool.run-script]\na = 'echo main'\npost-a = 'echo post; exit 3'\n")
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


class TestPoeKeys:
    def test_poe_tasks_run_under_the_uvtask_table(self, temp_dir: Path) -> None:
        scripts = (
            "[tool.run-script]\n"
            'test = { cmd = "echo test", help = "Run the tests" }\n'
            'lint.shell = "echo li && echo nt"\n'
            'all.sequence = ["lint", { cmd = "echo inline" }, { shell = "echo in && echo line" }]\n'
            'bare = [{ cmd = "echo first" }, "test"]\n'
            'check.parallel = ["test", { cmd = "echo inline" }]\n'
        )
        write(temp_dir, scripts)
        assert run_uvtask(temp_dir, "test", "x").stdout == "test x\n"
        assert run_uvtask(temp_dir, "all").stdout.split() == ["li", "nt", "inline", "in", "line"]
        assert run_uvtask(temp_dir, "bare").stdout.split() == ["first", "test"]
        result = run_uvtask(temp_dir, "check")
        assert (result.returncode, result.stderr) == (0, "")
        assert sorted(result.stdout.splitlines()) == ["check:2 | inline", "test    | test"]
        result = run_uvtask(temp_dir, "--help")
        assert "Run the tests" in result.stdout
        assert "warning" not in result.stderr
        assert "Commands, run in parallel:\n  test\n  echo inline\n" in run_uvtask(temp_dir, "help", "check").stdout

    @pytest.mark.parametrize("key", ["cmd", "shell"])
    def test_a_command_is_not_the_name_of_a_script(self, temp_dir: Path, key: str) -> None:
        scripts = f'[tool.run-script]\nhostname = "echo WRONG"\na.{key} = "hostname"\nb = [{{ {key} = "hostname" }}]\nc.command = "hostname"\n'
        write(temp_dir, scripts)
        for name in ("a", "b"):
            result = run_uvtask(temp_dir, name)
            assert (result.returncode, "WRONG" in result.stdout) == (0, False)
        assert run_uvtask(temp_dir, "c").stdout.strip() == "WRONG"

    def test_the_lines_of_cmd_are_one_command(self, temp_dir: Path) -> None:
        write(temp_dir, '[tool.run-script]\na.cmd = """\necho one   # a comment\n  two\n\n  # another\n  three#3\n"""\n')
        result = run_uvtask(temp_dir, "a", "four")
        assert (result.returncode, result.stdout.split()) == (0, ["one", "two", "three#3", "four"])

    @pytest.mark.parametrize(
        ("value", "message"),
        [
            ('{ cmd = "a", command = "b" }', "use only one of 'command' and 'cmd'"),
            ('{ sequence = ["a"], parallel = ["b"] }', "use only one of 'sequence' and 'parallel'"),
            ('{ cmd = "a", help = "b", description = "c" }', "use only one of 'description' and 'help'"),
            ('{ cmd = ["a"] }', "'cmd' must be a string"),
            ('{ sequence = "a" }', "'sequence' must be a list"),
            ('{ cmd = "a", help = 1 }', "'help' must be a string"),
            ('{ cmd = "a", parallel = true }', "'parallel' needs a list"),
            ('[{ cmd = "a", env = {} }]', "list entries must be"),
            ('[{ script = "a:b" }]', "list entries must be"),
            ('{ parallel = ["a", ["b"]] }', "list entries must be"),
            ('{ script = "a:b" }', "table is missing a 'command' key"),
        ],
    )
    def test_wrong_values_are_config_errors(self, temp_dir: Path, value: str, message: str) -> None:
        result = run_uvtask(write(temp_dir, f"[tool.run-script]\na = {value}\n"), "a")
        assert (result.returncode, result.stdout) == (1, "")
        assert f"Invalid script value for 'a': {message}" in result.stderr


class TestTaskipyHooks:
    def test_run_around_the_script_and_are_left_out_of_the_help(self, temp_dir: Path) -> None:
        write(temp_dir, '[tool.run-script]\npre_test = "echo PRE"\ntest = { cmd = "echo TEST", help = "Run" }\npost_test = "echo POST"\nall = ["test"]\n')
        for name in ("test", "all"):
            assert run_uvtask(temp_dir, name).stdout.split() == ["PRE", "TEST", "POST"]
        assert run_uvtask(temp_dir, "--no-hooks", "test").stdout.split() == ["TEST"]
        assert run_uvtask(temp_dir, "pre_test").stdout.split() == ["PRE"]
        assert "pre_test" not in run_uvtask(temp_dir, "--help").stdout

    def test_cannot_be_mixed_with_another_style(self, temp_dir: Path) -> None:
        write(temp_dir, '[tool.run-script]\npre_test = "echo PRE"\npre-test = "echo PRE"\ntest = "echo TEST"\n')
        result = run_uvtask(temp_dir, "test")
        assert (result.returncode, result.stdout) == (1, "")
        assert "Composer-style (pre-test, post-test), taskipy-style (pre_test, post_test)" in result.stderr
