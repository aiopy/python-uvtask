"""Runs commands at the same time. Only loaded for scripts that ask for it."""

from __future__ import annotations

import os
import signal
import sys
from collections import deque
from collections.abc import Callable, Generator
from contextlib import contextmanager
from subprocess import DEVNULL, PIPE, Popen, run  # nosec B404
from threading import Lock, Thread, Timer, current_thread, main_thread
from typing import IO, NamedTuple

from uvtask.colors import AnsiColorFormatter, ColorSupportService, EnvironmentColorSupportChecker, preference_manager
from uvtask.executor import CommandExecutor, build_env
from uvtask.text import sanitize_terminal_text
from uvtask.types import ScriptOptions

INTERRUPTED = 128 + signal.SIGINT
TERMINATED = 128 + signal.SIGTERM
# How long a command has to end by itself when another one fails.
STOP_TIMEOUT = 10.0
_STDOUT = 1
_STDERR = 2
_LABEL_STYLES = ("teal", "yellow", "green", "magenta", "blue")


def _send_signal(process: Popen[bytes], number: int) -> None:
    """Send the signal to the command and to everything it started."""
    if sys.platform == "win32":
        # There are no signals, and ending cmd.exe would leave its child running.
        taskkill = os.path.join(os.environ.get("SYSTEMROOT", r"C:\Windows"), "System32", "taskkill.exe")
        run([taskkill, "/T", "/F", "/PID", str(process.pid)], check=False, stdin=DEVNULL, stdout=DEVNULL, stderr=DEVNULL)  # nosec B603
        return
    # The process is not reaped yet, so nobody else can have its number.
    for each in (number, signal.SIGCONT):
        try:
            os.killpg(process.pid, each)
        except (ProcessLookupError, PermissionError):
            return  # It has just ended. macOS answers with the second one.


class BranchSet:
    """The branches of one parallel script, which may be inside a branch of another one."""

    def __init__(self, parent: BranchSet | None = None):
        self._parent = parent
        self._failed = False

    def fail(self) -> None:
        self._failed = True

    def is_stopped(self) -> bool:
        return self._failed or (self._parent is not None and self._parent.is_stopped())


class ProcessGroup:
    """The processes that are running now, in all the branches."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._output_lock = Lock()
        self._processes: dict[Popen[bytes], BranchSet] = {}
        self._stopped: set[Popen[bytes]] = set()
        # The exit code of uvtask, once something asked it to stop.
        self.stop_code: int | None = None

    def start(self, command: str, quiet_count: int, options: ScriptOptions, branches: BranchSet) -> Popen[bytes] | None:
        with self._lock:
            if self.stop_code is not None or branches.is_stopped():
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
                # A group of its own, to reach also what the shell starts.
                process_group=0 if os.name == "posix" else None,
            )  # nosec B602
            self._processes[process] = branches
            return process

    @staticmethod
    def _build_env(options: ScriptOptions) -> dict[str, str] | None:
        # The commands write to a pipe, so they cannot see that their output ends in a terminal.
        if sys.stdout.isatty() and preference_manager.supports_color():
            return build_env(options, {"FORCE_COLOR": os.environ.get("FORCE_COLOR", "1")})
        return build_env(options)

    def finish(self, process: Popen[bytes]) -> tuple[int, bool]:
        """Return the exit code and whether the process was stopped because another one failed."""
        exit_code = process.wait()
        with self._lock:
            del self._processes[process]
            return exit_code, process in self._stopped

    def write(self, descriptor: int, data: bytes) -> None:
        with self._output_lock:
            while data:
                data = data[os.write(descriptor, data) :]

    def stop_branches(self, branches: BranchSet) -> None:
        """End what the branches are running and start nothing else in them, because one failed."""
        with self._lock:
            if self.stop_code is not None or branches.is_stopped():
                return
            branches.fail()
            processes = [process for process, owner in self._processes.items() if owner.is_stopped()]
            self._stopped.update(processes)
            for process in processes:
                _send_signal(process, signal.SIGTERM)
        if processes and sys.platform != "win32":
            timer = Timer(STOP_TIMEOUT, self._kill, [processes])
            timer.daemon = True
            timer.start()

    def stop(self, number: int) -> None:
        """Start nothing else and pass the signal on."""
        with self._lock:
            self.stop_code = 128 + number
            # On Windows the commands share the console, so Ctrl-C reaches them by itself.
            if sys.platform != "win32" or number != signal.SIGINT:
                for process in self._processes:
                    _send_signal(process, number)

    def kill(self) -> None:
        self._kill([*self._processes])

    def _kill(self, processes: list[Popen[bytes]]) -> None:
        with self._lock:
            for process in processes:
                if process in self._processes:
                    _send_signal(process, signal.SIGTERM if sys.platform == "win32" else signal.SIGKILL)


class ParallelResult(NamedTuple):
    exit_codes: list[int]
    # The positions of the branches that were stopped because another one failed.
    stopped: set[int]
    # The exit code of uvtask, if it was told to stop.
    stop_code: int | None


class BranchExecutor(CommandExecutor):
    """Runs the commands of one branch and puts its label before each line they print."""

    def __init__(self, group: ProcessGroup, branches: BranchSet, label: str, style: str):
        self.group = group
        self.branches = branches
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
        process = self.group.start(command, quiet_count, options, self.branches)
        if process is None:
            self.stopped = self.group.stop_code is None
            return TERMINATED if self.stopped else INTERRUPTED
        copies = [
            Thread(target=self._copy, args=(pipe, descriptor), daemon=True)
            for pipe, descriptor in ((process.stdout, _STDOUT), (process.stderr, _STDERR))
            if pipe is not None
        ]
        for copy in copies:
            copy.start()
        for copy in copies:
            copy.join()
        exit_code, self.stopped = self.group.finish(process)
        # It did not get to do all its work, even if it ends well when it is stopped.
        return exit_code or TERMINATED if self.stopped else exit_code


@contextmanager
def _received_signals() -> Generator[deque[int], None, None]:
    """Collect the signals that end uvtask, instead of ending it while its commands go on."""
    received: deque[int] = deque()
    previous = {}
    if current_thread() is main_thread():
        # The commands are in groups of their own, so closing the terminal does not reach them.
        for name in ("SIGINT", "SIGTERM", "SIGHUP"):
            number = getattr(signal, name, None)
            if number is not None and signal.getsignal(number) in (signal.SIG_DFL, signal.default_int_handler):
                previous[number] = signal.signal(number, lambda number, _frame: received.append(number))
    try:
        yield received
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)


def _wait(threads: list[Thread], group: ProcessGroup, received: deque[int]) -> None:
    """Wait for the branches. The first signal lets the commands finish, the next one does not."""
    while True:
        # Handlers only run between waits on Windows, so none of them can be long.
        alive = next((thread for thread in threads if thread.is_alive()), None)
        if alive is not None:
            alive.join(0.1)
        if received and group.stop_code is not None:
            group.kill()
            return
        if received:
            group.stop(received.popleft())
        elif alive is None:
            return


def run_branches(
    labels: list[str],
    run_branch: Callable[[int, CommandExecutor], int],
    parent: CommandExecutor,
    stop_on_failure: bool = True,
) -> ParallelResult:
    """Run all the branches at once. Unless told otherwise, the first one that fails stops the others."""
    inner = isinstance(parent, BranchExecutor)
    group = parent.group if inner else ProcessGroup()
    branches = BranchSet(parent.branches if inner else None)
    labels = [sanitize_terminal_text(label) for label in labels]
    width = max(map(len, labels), default=0)
    exit_codes = [0] * len(labels)
    stopped: set[int] = set()
    errors: list[Exception] = []

    def run_one(index: int) -> None:
        try:
            executor = BranchExecutor(group, branches, labels[index].ljust(width), _LABEL_STYLES[index % len(_LABEL_STYLES)])
            exit_codes[index] = run_branch(index, executor)
            if executor.stopped:
                stopped.add(index)
            elif exit_codes[index] != 0 and stop_on_failure:
                group.stop_branches(branches)
        except Exception as error:
            errors.append(error)

    threads = [Thread(target=run_one, args=(index,), daemon=True) for index in range(len(labels))]
    sys.stdout.flush()
    # Before the first command starts, or a signal could leave it running on its own.
    with _received_signals() as received:
        for thread in threads:
            thread.start()
        _wait(threads, group, received)
    if errors:
        raise errors[0]
    # Without a failure of its own, it was a failure outside of this script that stopped it.
    parent.stopped = bool(stopped) and not any(code != 0 and index not in stopped for index, code in enumerate(exit_codes))
    return ParallelResult(exit_codes, stopped, group.stop_code)
