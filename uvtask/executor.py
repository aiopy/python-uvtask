from __future__ import annotations

import os
from sys import stderr

from uvtask.colors import color_service, preference_manager
from uvtask.text import sanitize_terminal_text
from uvtask.types import ScriptOptions

_SHELL = "/bin/sh"
_NO_OPTIONS = ScriptOptions()


def _reset_for_exec(descriptors: list[str]) -> None:
    """Leave the process as subprocess leaves a child: default signals and only the standard streams."""
    import signal  # noqa: PLC0415

    # Python ignores these two at startup, and an ignored signal stays ignored after exec.
    for name in ("SIGPIPE", "SIGXFSZ"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), signal.SIG_DFL)
    for descriptor in map(int, descriptors):
        try:
            if descriptor > 2:
                os.set_inheritable(descriptor, False)
        except OSError:
            pass  # The one that listed the directory is already closed.


def _build_env(options: ScriptOptions) -> dict[str, str] | None:
    if not options.env:
        return None
    env = os.environ.copy()
    for name, value in options.env.items():
        # Windows ignores the case of the names, and os.environ holds them in upper case.
        env[name.upper() if os.name == "nt" else name] = value
    return env


class CommandExecutor:
    """Runs the shell strings authored in pyproject.toml.

    shell=True is required: scripts are free-form shell (pipes, redirection, multiline
    blocks), so the manifest is trusted the same way a Makefile or npm script is.
    Arguments forwarded from the CLI are *not* trusted and are quoted by
    commands._join_script_args before they reach this point.
    """

    def _print_verbose_command(self, command: str, cwd: str | None) -> None:
        text = f"Running: {command}" if cwd is None else f"Running in {cwd}: {command}"
        cmd_text = color_service.bold_teal(text) if preference_manager.supports_color() else text
        print(cmd_text, file=stderr)

    def _print_verbose_exit_code(self, exit_code: int) -> None:
        exit_text = color_service.bold_green(f"Exit code: {exit_code}") if exit_code == 0 else color_service.bold_red(f"Exit code: {exit_code}")
        print(exit_text, file=stderr)

    def replace_process(self, command: str, options: ScriptOptions = _NO_OPTIONS) -> None:
        """Turn this process into the command, or return when the platform cannot do it.

        It saves loading subprocess and shutting Python down, and signals go straight to
        the command. Nothing can run afterwards, so it only suits the last command.
        """
        # Windows has no exec that keeps the process, and there is no /bin/sh on Android.
        if os.name != "posix" or not os.path.exists(_SHELL):
            return
        try:
            descriptors = os.listdir("/dev/fd")
        except OSError:
            return
        if options.cwd is not None:
            try:
                os.chdir(options.cwd)
            except OSError:
                return  # execute reports it.
        os.environ.update(options.env)
        _reset_for_exec(descriptors)
        # See the class docstring for why a shell is intended here.
        os.execv(_SHELL, [_SHELL, "-c", command])  # nosec B606

    def _execute_quiet(self, command: str, quiet_count: int, verbose_count: int, options: ScriptOptions) -> int:
        from subprocess import DEVNULL, run  # noqa: PLC0415  # nosec B404

        # See the class docstring for why shell=True is intended here.
        result = run(
            command,
            shell=True,
            check=False,
            stdout=DEVNULL if quiet_count >= 1 else None,
            stderr=DEVNULL if quiet_count >= 2 else None,
            env=_build_env(options),
            cwd=options.cwd,
        )  # nosec B602
        if verbose_count > 0:
            self._print_verbose_exit_code(result.returncode)
        return result.returncode

    def _execute_normal(self, command: str, verbose_count: int, options: ScriptOptions) -> int:
        # subprocess is slow to load, and replace_process does not need it.
        from subprocess import run  # noqa: PLC0415  # nosec B404

        # See the class docstring for why shell=True is intended here.
        result = run(command, check=False, shell=True, env=_build_env(options), cwd=options.cwd)  # nosec B602
        if verbose_count > 0:
            self._print_verbose_exit_code(result.returncode)
        return result.returncode

    def execute(
        self,
        command: str,
        quiet_count: int = 0,
        verbose_count: int = 0,
        options: ScriptOptions = _NO_OPTIONS,
    ) -> int:
        if options.cwd is not None and not os.path.isdir(options.cwd):
            if quiet_count < 2:
                print(f"{color_service.bold_red('error')}: '{sanitize_terminal_text(options.cwd)}' is not a directory", file=stderr)
            return 1
        try:
            if verbose_count > 0:
                self._print_verbose_command(command, options.cwd)

            if quiet_count > 0:
                return self._execute_quiet(command, quiet_count, verbose_count, options)
            return self._execute_normal(command, verbose_count, options)
        except KeyboardInterrupt:
            if verbose_count > 0:
                print(color_service.bold_red("Interrupted by user"), file=stderr)
            return 130


command_executor = CommandExecutor()
