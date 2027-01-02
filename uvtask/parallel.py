"""Runs commands at the same time. Only loaded for scripts that ask for it."""

from __future__ import annotations

import os
import signal
import sys
from collections.abc import Callable
from subprocess import DEVNULL, PIPE, Popen  # nosec B404
from threading import Lock, Thread, current_thread, main_thread
from typing import IO, TypeVar

from uvtask.colors import AnsiColorFormatter, ColorSupportService, EnvironmentColorSupportChecker, preference_manager
from uvtask.executor import CommandExecutor, build_env
from uvtask.text import sanitize_terminal_text
from uvtask.types import ScriptOptions

T = TypeVar("T")

INTERRUPTED = 128 + signal.SIGINT
TERMINATED = 128 + signal.SIGTERM
_STDOUT = 1
_STDERR = 2
_LABEL_STYLES = ("teal", "yellow", "green", "magenta", "blue")


class _Terminated(BaseException):
    """SIGTERM arrived."""


def _raise_terminated(_signal: int, _frame: object) -> None:
    raise _Terminated


class ProcessGroup:
    """The processes that are running now, in all the branches."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._output_lock = Lock()
        self._processes: set[Popen[bytes]] = set()
        # The exit code of uvtask, once something asked it to stop.
        self.stop_code: int | None = None

    def start(self, command: str, quiet_count: int, options: ScriptOptions) -> Popen[bytes] | None:
        with self._lock:
            if self.stop_code is not None:
                return None
            # See CommandExecutor for why shell=True is intended here.
            process = Popen(
                command,
                shell=True,
                stdin=DEVNULL,
                stdout=DEVNULL if quiet_count >= 1 else PIPE,
                stderr=DEVNULL if quiet_count >= 2 else PIPE,
                env=self._build_env(options),
                cwd=options.cwd,
            )  # nosec B602
            self._processes.add(process)
            return process

    @staticmethod
    def _build_env(options: ScriptOptions) -> dict[str, str] | None:
        # The commands write to a pipe, so they cannot see that their output ends in a terminal.
        if sys.stdout.isatty() and preference_manager.supports_color():
            return build_env(options, {"FORCE_COLOR": os.environ.get("FORCE_COLOR", "1")})
        return build_env(options)

    def finish(self, process: Popen[bytes]) -> int:
        exit_code = process.wait()
        with self._lock:
            self._processes.discard(process)
        return exit_code

    def write(self, descriptor: int, data: bytes) -> None:
        with self._output_lock:
            while data:
                data = data[os.write(descriptor, data) :]

    def stop(self, exit_code: int) -> None:
        """Start nothing else. Ctrl-C reaches the commands by itself, since they share the terminal."""
        with self._lock:
            self.stop_code = exit_code
            if exit_code == TERMINATED:
                for process in self._processes:
                    process.terminate()

    def kill(self) -> None:
        with self._lock:
            for process in self._processes:
                process.kill()


class BranchExecutor(CommandExecutor):
    """Runs the commands of one branch and puts its label before each line they print."""

    def __init__(self, group: ProcessGroup, label: str, style: str):
        self.group = group
        self._prefixes = {
            _STDOUT: self._build_prefix(label, style, "stdout"),
            _STDERR: self._build_prefix(label, style, "stderr"),
        }

    @staticmethod
    def _build_prefix(label: str, style: str, stream_name: str) -> bytes:
        colors = ColorSupportService(preference_manager.get_preference(), EnvironmentColorSupportChecker(stream_name))
        prefix = f"{label} |"
        return f"{AnsiColorFormatter().format(prefix, style) if colors.supports_color() else prefix} ".encode(errors="replace")

    def _log(self, text: str) -> None:
        for line in text.splitlines():
            self._write_line(_STDERR, line.encode(errors="replace"))

    def _write_line(self, descriptor: int, line: bytes) -> None:
        self.group.write(descriptor, self._prefixes[descriptor] + line.rstrip(b"\r\n") + os.linesep.encode())

    def _copy(self, pipe: IO[bytes], descriptor: int) -> None:
        # When nobody reads our output any more, closing the pipe lets the command find out.
        with pipe:
            try:
                for line in pipe:
                    self._write_line(descriptor, line)
            except OSError:
                pass

    def _run(self, command: str, quiet_count: int, options: ScriptOptions) -> int:
        process = self.group.start(command, quiet_count, options)
        if process is None:
            return INTERRUPTED
        copies = [
            Thread(target=self._copy, args=(pipe, descriptor), daemon=True)
            for pipe, descriptor in ((process.stdout, _STDOUT), (process.stderr, _STDERR))
            if pipe is not None
        ]
        for copy in copies:
            copy.start()
        for copy in copies:
            copy.join()
        return self.group.finish(process)


def _wait(threads: list[Thread], group: ProcessGroup) -> None:
    """Wait for the branches. The first signal lets the commands finish, the next one does not."""
    handles_signals = current_thread() is main_thread() and signal.getsignal(signal.SIGTERM) == signal.SIG_DFL
    if handles_signals:
        signal.signal(signal.SIGTERM, _raise_terminated)
    try:
        while True:
            try:
                for thread in threads:
                    while thread.is_alive():
                        # Windows only notices Ctrl-C between waits.
                        thread.join(0.1)
                return
            except (KeyboardInterrupt, _Terminated) as error:
                if group.stop_code is not None:
                    group.kill()
                    return
                group.stop(INTERRUPTED if isinstance(error, KeyboardInterrupt) else TERMINATED)
    finally:
        if handles_signals:
            signal.signal(signal.SIGTERM, signal.SIG_DFL)


def run_branches(labels: list[str], run_branch: Callable[[int, CommandExecutor], T], parent: CommandExecutor) -> tuple[list[T], int | None]:
    """Run all the branches at once and return their results, and the exit code if they were told to stop."""
    group = parent.group if isinstance(parent, BranchExecutor) else ProcessGroup()
    labels = [sanitize_terminal_text(label) for label in labels]
    width = max(map(len, labels), default=0)
    results: dict[int, T] = {}
    errors: list[Exception] = []

    def run(index: int) -> None:
        try:
            executor = BranchExecutor(group, labels[index].ljust(width), _LABEL_STYLES[index % len(_LABEL_STYLES)])
            results[index] = run_branch(index, executor)
        except Exception as error:
            errors.append(error)

    threads = [Thread(target=run, args=(index,), daemon=True) for index in range(len(labels))]
    sys.stdout.flush()
    for thread in threads:
        thread.start()
    _wait(threads, group)
    if errors:
        raise errors[0]
    return [results[index] for index in sorted(results)], group.stop_code
