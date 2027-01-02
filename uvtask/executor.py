from __future__ import annotations

import os
from sys import stderr

from uvtask.colors import color_service, preference_manager

_SHELL = "/bin/sh"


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


class CommandExecutor:
    """Runs the shell strings authored in pyproject.toml.

    shell=True is required: scripts are free-form shell (pipes, redirection, multiline
    blocks), so the manifest is trusted the same way a Makefile or npm script is.
    Arguments forwarded from the CLI are *not* trusted and are quoted by
    commands._join_script_args before they reach this point.
    """

    def _print_verbose_command(self, command: str) -> None:
        cmd_text = color_service.bold_teal(f"Running: {command}") if preference_manager.supports_color() else f"Running: {command}"
        print(cmd_text, file=stderr)

    def _print_verbose_exit_code(self, exit_code: int) -> None:
        exit_text = color_service.bold_green(f"Exit code: {exit_code}") if exit_code == 0 else color_service.bold_red(f"Exit code: {exit_code}")
        print(exit_text, file=stderr)

    def replace_process(self, command: str) -> None:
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
        _reset_for_exec(descriptors)
        # See the class docstring for why a shell is intended here.
        os.execv(_SHELL, [_SHELL, "-c", command])  # nosec B606

    def _execute_quiet(self, command: str, quiet_count: int, verbose_count: int) -> int:
        from subprocess import DEVNULL, run  # noqa: PLC0415  # nosec B404

        # See the class docstring for why shell=True is intended here.
        result = run(
            command,
            shell=True,
            check=False,
            stdout=DEVNULL if quiet_count >= 1 else None,
            stderr=DEVNULL if quiet_count >= 2 else None,
        )  # nosec B602
        if verbose_count > 0:
            self._print_verbose_exit_code(result.returncode)
        return result.returncode

    def _execute_normal(self, command: str, verbose_count: int) -> int:
        # subprocess is slow to load, and replace_process does not need it.
        from subprocess import run  # noqa: PLC0415  # nosec B404

        # See the class docstring for why shell=True is intended here.
        result = run(command, check=False, shell=True)  # nosec B602
        if verbose_count > 0:
            self._print_verbose_exit_code(result.returncode)
        return result.returncode

    def execute(
        self,
        command: str,
        quiet_count: int = 0,
        verbose_count: int = 0,
    ) -> int:
        try:
            if verbose_count > 0:
                self._print_verbose_command(command)

            if quiet_count > 0:
                return self._execute_quiet(command, quiet_count, verbose_count)
            return self._execute_normal(command, verbose_count)
        except KeyboardInterrupt:
            if verbose_count > 0:
                print(color_service.bold_red("Interrupted by user"), file=stderr)
            return 130


command_executor = CommandExecutor()
