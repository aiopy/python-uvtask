from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from itertools import chain
from shlex import join as shlex_join
from sys import exit, platform, stderr
from typing import TYPE_CHECKING, NamedTuple, Self, TypeAlias

from uvtask.colors import color_service, preference_manager
from uvtask.executor import CommandExecutor
from uvtask.hooks import HookDiscoverer, hook_discoverer
from uvtask.text import CommandMatcher, sanitize_terminal_text
from uvtask.types import ArgumentError, OptionsMapping, ScriptOptions, ScriptsMapping, ShellCommand

if TYPE_CHECKING:
    from uvtask.formatters import CustomArgumentParser

MAX_RESOLVED_COMMANDS = 512
MAX_RESOLUTION_DEPTH = 64

_NO_OPTIONS = ScriptOptions()


class CommandValidator:
    def __init__(self, command_matcher: CommandMatcher | None = None):
        self._matcher = command_matcher or CommandMatcher()

    def validate_exists(self, command_name: str, scripts: ScriptsMapping) -> None:
        if command_name not in scripts:
            error_text = color_service.bold_red("error")
            usage_text = color_service.bold_green("Usage:")
            prog_text = color_service.bold_teal("uvtask")
            options_text = color_service.teal("[OPTIONS]")
            command_text = color_service.teal("<COMMAND>")
            help_text = color_service.bold_teal("--help")

            print(f"{error_text}: unrecognized subcommand '{color_service.yellow(command_name)}'", file=stderr)

            available_commands = list(scripts.keys())
            similar = self._matcher.find_similar(command_name, available_commands)
            if similar:
                tip_text = color_service.yellow("tip")
                similar_cmd = color_service.yellow(f"'{similar}'")
                print(f"\n  {tip_text}: a similar subcommand exists: {similar_cmd}", file=stderr)

            print(f"\n{usage_text} {prog_text} {options_text} {command_text}", file=stderr)
            print(f"\nFor more information, try '{help_text}'.", file=stderr)
            exit(1)


class Command(str):
    """A shell command that remembers where pyproject.toml defines it."""

    source: str
    path: tuple[str, ...]

    def __new__(cls, text: str, source: str | None = None, path: Iterable[str] = ()) -> Self:
        command = super().__new__(cls, text)
        # Without the forwarded arguments, which may hold something that should not be in a log.
        command.source = text if source is None else source
        # The names of the scripts that lead to it, from the one that was asked for.
        command.path = tuple(path)
        return command


class ScriptRun(NamedTuple):
    """A referenced script that has hooks of its own, which run around its commands."""

    pre_hooks: list[Step]
    commands: list[Step]
    post_hooks: list[Step]


class Branch(NamedTuple):
    """One of the entries that run at the same time."""

    label: str
    steps: list[Step]


class ParallelRun(NamedTuple):
    branches: list[Branch]
    ignore_fail: str | None = None


Step: TypeAlias = "Command | ScriptRun | ParallelRun"


def _flatten(steps: Iterable[Step]) -> Iterator[Command]:
    for step in steps:
        if isinstance(step, Command):
            yield step
        elif isinstance(step, ParallelRun):
            yield from _flatten(chain.from_iterable(branch.steps for branch in step.branches))
        else:
            yield from _flatten(chain(*step))


def _count_commands(steps: Iterable[Step]) -> int:
    return sum(1 for _ in _flatten(steps))


def _merge_options(path: Iterable[str], options: OptionsMapping) -> ScriptOptions:
    """Combine the options of the scripts that lead to a command, where the closest to it win."""
    env: dict[str, str] = {}
    cwd = None
    for name in path:
        script = options.get(name, ScriptOptions())
        env.update(script.env)
        cwd = script.cwd or cwd
    return ScriptOptions(env, cwd)


def script_names(steps: Iterable[Step]) -> set[str]:
    """Return the names of all the scripts that take part in the steps."""
    return {name for command in _flatten(steps) for name in command.path}


def _append_args(command: str, script_args: str) -> str:
    # A newline left at the end of a multiline script would put the arguments on a line of
    # their own, where the shell runs them as another command.
    return f"{command.strip()} {script_args}".strip()


def _bind_arguments(
    script_name: str, script_args: Sequence[str], options: OptionsMapping, inherited: Mapping[str, str]
) -> tuple[Mapping[str, str], Sequence[str]]:
    declared = options.get(script_name, _NO_OPTIONS).args
    if not declared:
        return {}, script_args
    from uvtask.template import bind_arguments  # noqa: PLC0415

    return bind_arguments(script_name, declared, script_args, inherited)


class CommandResolver:
    def __init__(self, discoverer: HookDiscoverer | None = None):
        self._discoverer = discoverer or hook_discoverer

    def resolve(
        self,
        script: str | list[str],
        all_scripts: ScriptsMapping,
        path: list[str],
        script_args: Sequence[str] = (),
        with_hooks: bool = True,
        options: OptionsMapping | None = None,
        values: Mapping[str, str] | None = None,
    ) -> list[Step]:
        """Return the steps of a script, where values holds the named arguments of those that lead to it."""
        if not isinstance(script, str | list):
            raise ValueError(f"Invalid script format: expected a string or a list of strings, got {script!r}")

        options = options or {}
        name = path[-1] if path else ""
        own_values, script_args = _bind_arguments(name, script_args, options, values or {})
        values = {**(values or {}), **own_values}
        forwarded = _join_script_args(script_args)
        branches: list[Branch] = []
        steps: list[Step] = []
        for position, entry in enumerate([script] if isinstance(script, str) else script, start=1):
            # `pytest = "pytest"` can only mean the program, not the script itself.
            runs_own_program = isinstance(script, str) and name == entry
            entry_steps: list[Step]
            if entry in all_scripts and not runs_own_program and not isinstance(entry, ShellCommand):
                entry_steps = self._resolve_reference(entry, all_scripts, path, script_args, with_hooks, options, values)
                branches.append(Branch(entry, entry_steps))
            else:
                entry_steps = [self._build_command(entry, path, forwarded, options.get(name, _NO_OPTIONS).variables, own_values)]
                branches.append(Branch(f"{name}:{position}", entry_steps))
            steps.extend(entry_steps)
            if _count_commands(steps) > MAX_RESOLVED_COMMANDS:
                raise ValueError(f"'{path[0] if path else entry}' expands to more than {MAX_RESOLVED_COMMANDS} commands")
        if name in options and options[name].parallel:
            return [ParallelRun(branches, options[name].ignore_fail)]
        return steps

    @staticmethod
    def _build_command(entry: str, path: list[str], forwarded: str, variables: Mapping[str, str], values: Mapping[str, str]) -> Command:
        if platform == "win32" and "\n" in entry.strip():
            raise ValueError(f"'{path[-1] if path else entry}' has a multiline command, and cmd.exe runs only its first line; use a list of commands instead")
        if not variables and not values:
            return Command(_append_args(entry, forwarded), entry, path)
        from uvtask.template import render  # noqa: PLC0415

        return Command(render(entry, variables, values, forwarded), entry, path)

    def _resolve_reference(
        self,
        name: str,
        all_scripts: ScriptsMapping,
        path: list[str],
        script_args: Sequence[str],
        with_hooks: bool,
        options: OptionsMapping,
        values: Mapping[str, str],
    ) -> list[Step]:
        if name in path:
            raise ValueError(f"Circular reference detected: {' -> '.join(path)} -> {name}")

        # Each list reference multiplies the expansion, so without a depth bound a handful
        # of nested references resolve to millions of commands.
        if len(path) >= MAX_RESOLUTION_DEPTH:
            raise ValueError(f"'{name}' is nested more than {MAX_RESOLUTION_DEPTH} references deep")

        child_path = [*path, name]
        commands = self.resolve(all_scripts[name], all_scripts, child_path, script_args, with_hooks, options, values)
        pre_hooks, post_hooks = self._discoverer.discover(name, all_scripts) if with_hooks else ([], [])
        if not pre_hooks and not post_hooks:
            return commands
        return [
            ScriptRun(
                self.resolve_hooks(pre_hooks, all_scripts, child_path, options, script_args, values),
                commands,
                self.resolve_hooks(post_hooks, all_scripts, child_path, options, script_args, values),
            )
        ]

    def resolve_hooks(
        self,
        hooks: list[str],
        all_scripts: ScriptsMapping,
        path: list[str],
        options: OptionsMapping | None = None,
        script_args: Sequence[str] = (),
        values: Mapping[str, str] | None = None,
    ) -> list[Step]:
        """Return the steps of the hooks of the last script in path, which got the given arguments."""
        if not hooks:
            return []
        options = options or {}
        # Hooks never receive the forwarded arguments, only the named ones that they declare too.
        values = {**(values or {}), **_bind_arguments(path[-1], script_args, options, values or {})[0]}
        return [step for hook in hooks for step in self.resolve(all_scripts[hook], all_scripts, [*path, hook], options=options, values=values)]


class UnsupportedArgumentError(ArgumentError):
    """A forwarded argument cannot be passed on by the platform's shell."""


# Anything else is quoted. Quotes, unlike carets, also hold when a .cmd program such as npm
# makes cmd.exe read the arguments for a second time.
_NEEDS_CMD_QUOTES = re.compile(r"[^\w./:\\=@+,-]", re.ASCII)


def escape_for_cmd(arg: str, before_quote: bool = True) -> str:
    """Return the text that stands for the argument between double quotes."""
    if "\n" in arg or "\r" in arg:
        raise UnsupportedArgumentError("arguments with line breaks are not supported on Windows, because cmd.exe stops reading at the first one")
    # A doubled quote is a literal one for the program and keeps cmd.exe inside the quotes.
    arg = re.sub(r'(\\*)"', r'\1\1""', arg)
    if before_quote:
        arg = re.sub(r"(\\+)$", r"\1\1", arg)
    # Variables expand inside quotes too. "%cd:~,%" is an empty substring, so this leaves a
    # single percent sign that is not followed by a variable name.
    return arg.replace("%", "%%cd:~,%")


def quote_for_cmd(arg: str) -> str:
    if arg and not _NEEDS_CMD_QUOTES.search(arg):
        return arg
    return f'"{escape_for_cmd(arg)}"'


def _join_script_args(script_args: Sequence[str]) -> str:
    if platform == "win32":
        return " ".join(quote_for_cmd(arg) for arg in script_args)
    return shlex_join(script_args)


class CommandBuilder:
    def __init__(self, resolver: CommandResolver | None = None):
        self._resolver = resolver or CommandResolver()

    def build_commands(
        self,
        script: str | list[str],
        script_args: list[str],
        all_scripts: ScriptsMapping | None = None,
        command_name: str | None = None,
        with_hooks: bool = True,
        options: OptionsMapping | None = None,
    ) -> list[Step]:
        path = [command_name] if command_name is not None else []
        return self._resolver.resolve(script, all_scripts or {}, path, script_args, with_hooks, options)

    def build_hooks(
        self,
        hooks: list[str],
        all_scripts: ScriptsMapping,
        command_name: str,
        options: OptionsMapping | None = None,
        script_args: Sequence[str] = (),
    ) -> list[Step]:
        return self._resolver.resolve_hooks(hooks, all_scripts, [command_name], options, script_args)


class HelpCommandHandler:
    def __init__(self, command_matcher: CommandMatcher | None = None):
        self._matcher = command_matcher or CommandMatcher()

    def handle_help(
        self,
        help_command_name: str | None,
        scripts: ScriptsMapping,
        script_descriptions: dict[str, str],
        parser: CustomArgumentParser,
        options: OptionsMapping | None = None,
    ) -> None:
        if help_command_name:
            self._show_command_help(help_command_name, scripts, script_descriptions, options or {})
        else:
            self._show_general_help(parser)

    def _validate_command_exists(self, command_name: str, scripts: ScriptsMapping) -> None:
        if command_name not in scripts:
            error_text = color_service.bold_red("error")
            print(f"{error_text}: unknown command '{color_service.yellow(command_name)}'", file=stderr)

            available_commands = list(scripts.keys())
            similar = self._matcher.find_similar(command_name, available_commands)
            if similar:
                tip_text = color_service.yellow("tip")
                similar_cmd = color_service.yellow(f"'{similar}'")
                print(f"\n  {tip_text}: a similar command exists: {similar_cmd}", file=stderr)

            exit(1)

    def _print_description_or_example(self, command_name: str, scripts: ScriptsMapping, script_descriptions: dict[str, str]) -> None:
        description = sanitize_terminal_text(script_descriptions.get(command_name, ""))
        if description:
            print(description)
            return

        no_desc_text = color_service.yellow("No description provided") if preference_manager.supports_color() else "No description provided"
        print(no_desc_text)
        print()
        print("To add a description, update your pyproject.toml:")
        print()

        actual_command = scripts.get(command_name, "...")
        command_name = sanitize_terminal_text(command_name)
        if isinstance(actual_command, list):
            actual_command = actual_command[0] if actual_command else "..."
        actual_command = sanitize_terminal_text(actual_command)
        escaped_command = actual_command.replace('"', '\\"').replace('\n', '\\n')
        if len(actual_command) > 50 or '\n' in actual_command:
            example_cmd = (
                color_service.bold_teal(f'  {command_name} = {{ command = "...", description = "Your description here" }}')
                if preference_manager.supports_color()
                else f'  {command_name} = {{ command = "...", description = "Your description here" }}'
            )
        else:
            example_cmd = (
                color_service.bold_teal(f'  {command_name} = {{ command = "{escaped_command}", description = "Your description here" }}')
                if preference_manager.supports_color()
                else f'  {command_name} = {{ command = "{escaped_command}", description = "Your description here" }}'
            )
        print(example_cmd)

    def _print_commands(self, script: str | list[str], parallel: bool) -> None:
        commands = [script] if isinstance(script, str) else script
        title = "Command:" if len(commands) == 1 else "Commands, run in parallel:" if parallel else "Commands:"
        print(color_service.bold_green(title))
        for command in commands:
            for line in sanitize_terminal_text(command).strip().splitlines():
                print(f"  {line}")
        print()

    @staticmethod
    def _expand_variables(commands: str | list[str], script: ScriptOptions) -> str | list[str]:
        """Show what would run, since a variable can hold any part of a command."""
        if not script.variables:
            return commands
        from uvtask.template import expand_variables  # noqa: PLC0415

        if isinstance(commands, str):
            return expand_variables(commands, script.variables, script.args)
        return [expand_variables(command, script.variables, script.args) for command in commands]

    @staticmethod
    def _print_arguments(script: ScriptOptions) -> None:
        if not script.args:
            return
        print(color_service.bold_green("Arguments:"))
        width = max(map(len, script.args))
        for name, argument in script.args.items():
            details = ["required" if argument.default is None else f"default: {argument.default}"]
            if argument.choices:
                details.append(f"possible values: {', '.join(argument.choices)}")
            text = f"{argument.description} [{'; '.join(details)}]".strip()
            print(f"  {color_service.bold_teal(f'--{name}')}{' ' * (width - len(name))}  {' '.join(sanitize_terminal_text(text).split())}")
        print()

    def _print_usage_info(self, command_name: str) -> None:
        command_name = sanitize_terminal_text(command_name)
        command_cmd = color_service.bold_teal(command_name) if preference_manager.supports_color() else command_name
        usage_text = color_service.bold_green("Usage:") if preference_manager.supports_color() else "Usage:"
        prog_text = color_service.bold_teal("uvtask") if preference_manager.supports_color() else "uvtask"
        options_text = color_service.teal("[OPTIONS]") if preference_manager.supports_color() else "[OPTIONS]"
        args_text = color_service.teal("[ARGS]...") if preference_manager.supports_color() else "[ARGS]..."
        print(f"{usage_text} {prog_text} {options_text} {command_cmd} {args_text}")
        print()
        help_cmd_text = color_service.bold("uvtask help <command>") if preference_manager.supports_color() else "uvtask help <command>"
        print(f"Use `{help_cmd_text}` for more information on a specific command.")
        print()

    def _show_command_help(self, command_name: str, scripts: ScriptsMapping, script_descriptions: dict[str, str], options: OptionsMapping) -> None:
        self._validate_command_exists(command_name, scripts)
        preference_manager.set_output_stream("stdout")
        self._print_description_or_example(command_name, scripts, script_descriptions)
        print()
        script = options.get(command_name, _NO_OPTIONS)
        self._print_commands(self._expand_variables(scripts[command_name], script), script.parallel)
        self._print_arguments(script)
        self._print_usage_info(command_name)
        exit(0)

    def _show_general_help(self, parser: CustomArgumentParser) -> None:
        preference_manager.set_output_stream("stdout")
        original_epilog = parser.epilog
        help_cmd_text = color_service.bold("uvtask help <command>")
        parser.epilog = f"\n\nUse `{help_cmd_text}` for more information on a specific command."
        parser.print_help()
        print()
        parser.epilog = original_epilog
        exit(0)


def _shell_exit_code(exit_code: int) -> int:
    # A command killed by a signal reports it as a negative number; shells use 128 + signal.
    return 128 - exit_code if exit_code < 0 else exit_code


def _describe_failure(command: Command, exit_code: int) -> str:
    first_line, *more_lines = sanitize_terminal_text(command.source).strip().splitlines() or [""]
    name = color_service.yellow(sanitize_terminal_text(command.path[-1])) if command.path else "command"
    text = f"{first_line} ..." if more_lines else first_line
    return f"{color_service.bold_red('error')}: '{name}' failed with exit code {exit_code}: {text}"


def _describe_stopped(stopped: list[str], failed: list[str]) -> str:
    stopped_names, failed_names = (", ".join(f"'{color_service.yellow(sanitize_terminal_text(name))}'" for name in names) for names in (stopped, failed))
    return f"{color_service.bold_yellow('warning')}: stopped {stopped_names} because {failed_names} failed"


class CommandExecutorOrchestrator:
    def __init__(
        self,
        executor: CommandExecutor,
        verbose_output: "VerboseOutputHandler" | None = None,
    ):
        self._executor = executor
        self._verbose = verbose_output or VerboseOutputHandler()
        self._reports_failures = False
        self._options: OptionsMapping = {}
        # In a parallel script they wait until the end, or the other output would bury them.
        self._messages: list[str] | None = None

    def _run_step(self, step: Step, quiet_count: int, verbose_count: int) -> int:
        if isinstance(step, Command):
            exit_code = self._executor.execute(step, quiet_count, verbose_count, _merge_options(step.path, self._options))
            if self._reports_failures and quiet_count < 2:
                self._report_failure(step, exit_code)
            return exit_code
        if isinstance(step, ParallelRun):
            return self._run_parallel(step, quiet_count, verbose_count)
        return self._run_script(step, quiet_count, verbose_count)

    def _report_failure(self, command: Command, exit_code: int) -> None:
        exit_code = _shell_exit_code(exit_code)
        # Whoever pressed Ctrl-C already knows why it stopped.
        if exit_code not in (0, 130) and not self._executor.stopped:
            self._report(_describe_failure(command, exit_code))

    def _report(self, message: str) -> None:
        if self._messages is None:
            print(message, file=stderr)
        else:
            self._messages.append(message)

    def _run_parallel(self, step: ParallelRun, quiet_count: int, verbose_count: int) -> int:
        from uvtask.parallel import run_branches  # noqa: PLC0415

        labels = [branch.label for branch in step.branches]
        messages: list[list[str]] = [[] for _ in labels]

        def run_branch(index: int, executor: CommandExecutor) -> int:
            orchestrator = CommandExecutorOrchestrator(executor, BranchVerboseOutputHandler())
            orchestrator._options = self._options
            orchestrator._reports_failures = self._reports_failures
            orchestrator._messages = messages[index]
            return orchestrator._execute_main_commands(step.branches[index].steps, quiet_count, verbose_count)

        result = run_branches(labels, run_branch, self._executor, stop_on_failure=step.ignore_fail is None)
        if result.stop_code is not None:
            return result.stop_code
        for message in chain.from_iterable(messages):
            self._report(message)
        failed = [index for index, exit_code in enumerate(result.exit_codes) if exit_code != 0 and index not in result.stopped]
        if step.ignore_fail is None and failed and result.stopped and self._reports_failures and quiet_count < 2:
            self._report(_describe_stopped([labels[index] for index in sorted(result.stopped)], [labels[index] for index in failed]))
        if step.ignore_fail == "return_zero":
            failed = []
            self._executor.stopped = bool(result.stopped)
        return next((result.exit_codes[index] for index in [*failed, *sorted(result.stopped)]), 0)

    def _run_script(self, script: ScriptRun, quiet_count: int, verbose_count: int, replace_process: bool = False) -> int:
        exit_code = self._execute_pre_hooks(script.pre_hooks, quiet_count, verbose_count)
        if exit_code != 0:
            return exit_code
        exit_code = self._execute_main_commands(script.commands, quiet_count, verbose_count, replace_process and not script.post_hooks)
        if exit_code != 0:
            return exit_code
        return self._execute_post_hooks(script.post_hooks, quiet_count, verbose_count)

    def _execute_pre_hooks(self, pre_hooks: list[Step], quiet_count: int, verbose_count: int) -> int:
        for hook in pre_hooks:
            exit_code = self._run_step(hook, quiet_count, verbose_count)
            if exit_code != 0:
                self._verbose.show_hook_failure("Pre-hook", exit_code, verbose_count)
                return exit_code
        return 0

    def _execute_main_commands(self, main_commands: list[Step], quiet_count: int, verbose_count: int, replace_process: bool = False) -> int:
        main_exit_code = 0
        for i, main_command in enumerate(main_commands):
            self._verbose.show_progress(i + 1, len(main_commands), verbose_count)
            if replace_process and isinstance(main_command, Command) and i == len(main_commands) - 1:
                self._executor.replace_process(main_command, _merge_options(main_command.path, self._options))
            exit_code = self._run_step(main_command, quiet_count, verbose_count)
            if exit_code != 0:
                main_exit_code = exit_code
                self._verbose.show_command_failure(exit_code, verbose_count)
                break
        return main_exit_code

    def _execute_post_hooks(self, post_hooks: list[Step], quiet_count: int, verbose_count: int) -> int:
        exit_code = 0
        for hook in post_hooks:
            hook_exit_code = self._run_step(hook, quiet_count, verbose_count)
            if exit_code == 0 and hook_exit_code != 0:
                exit_code = hook_exit_code
                self._verbose.show_hook_failure("Post-hook", hook_exit_code, verbose_count)
        return exit_code

    def execute(
        self,
        command_name: str,
        main_commands: list[Step],
        pre_hooks: list[Step],
        post_hooks: list[Step],
        quiet_count: int,
        verbose_count: int,
        options: OptionsMapping | None = None,
    ) -> None:
        self._options = options or {}
        try:
            self._verbose.show_execution_info(command_name, main_commands, pre_hooks, post_hooks, verbose_count)
            # With a single command it is clear which one failed.
            self._reports_failures = _count_commands([*pre_hooks, *main_commands, *post_hooks]) > 1
            # The last command can take over the process when nothing is left to do after it.
            replace_process = quiet_count == verbose_count == 0
            main_exit_code = self._run_script(ScriptRun(pre_hooks, main_commands, post_hooks), quiet_count, verbose_count, replace_process)
            self._verbose.show_final_exit_code(main_exit_code, verbose_count)
            exit(_shell_exit_code(main_exit_code))
        except KeyboardInterrupt:
            if verbose_count > 0:
                print(color_service.bold_red("Interrupted by user"), file=stderr)
            exit(130)


class VerboseOutputHandler:
    @staticmethod
    def show_execution_info(
        command_name: str,
        main_commands: list[Step],
        pre_hooks: list[Step],
        post_hooks: list[Step],
        verbose_count: int,
    ) -> None:
        if verbose_count > 0:
            print(color_service.bold_green(f"Command: {command_name}"), file=stderr)
            if pre_hooks:
                print(color_service.bold_green(f"Pre-hooks: {len(pre_hooks)}"), file=stderr)
            if len(main_commands) > 1:
                print(color_service.bold_green(f"Commands to execute: {len(main_commands)}"), file=stderr)
            if post_hooks:
                print(color_service.bold_green(f"Post-hooks: {len(post_hooks)}"), file=stderr)
            print("", file=stderr)

    @staticmethod
    def show_progress(position: int, total: int, verbose_count: int) -> None:
        if verbose_count > 0 and total > 1:
            print(color_service.bold_green(f"Executing command {position}/{total}"), file=stderr)

    @staticmethod
    def show_hook_failure(hook_type: str, exit_code: int, verbose_count: int) -> None:
        if verbose_count > 0:
            print(color_service.bold_red(f"{hook_type} failed with exit code {exit_code}"), file=stderr)

    @staticmethod
    def show_command_failure(exit_code: int, verbose_count: int) -> None:
        if verbose_count > 0:
            print(color_service.bold_red(f"Command failed with exit code {exit_code}"), file=stderr)

    @staticmethod
    def show_final_exit_code(exit_code: int, verbose_count: int) -> None:
        if verbose_count > 0:
            final_exit_text = (
                color_service.bold_green(f"Final exit code: {exit_code}") if exit_code == 0 else color_service.bold_red(f"Final exit code: {exit_code}")
            )
            print(final_exit_text, file=stderr)


class BranchVerboseOutputHandler(VerboseOutputHandler):
    """Leaves out the messages that do not tell which of the parallel scripts they are about."""

    @staticmethod
    def show_progress(position: int, total: int, verbose_count: int) -> None:
        pass

    @staticmethod
    def show_hook_failure(hook_type: str, exit_code: int, verbose_count: int) -> None:
        pass

    @staticmethod
    def show_command_failure(exit_code: int, verbose_count: int) -> None:
        pass
