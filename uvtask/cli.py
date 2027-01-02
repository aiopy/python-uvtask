from __future__ import annotations

from collections.abc import Collection
from os import chdir, getcwd
from sys import argv, exit, stderr
from tomllib import TOMLDecodeError
from typing import TYPE_CHECKING, NoReturn

from uvtask.colors import color_service, preference_manager
from uvtask.commands import (
    CommandBuilder,
    CommandExecutorOrchestrator,
    CommandValidator,
    HelpCommandHandler,
    Step,
    script_names,
)
from uvtask.config import ScriptLoader, ScriptValueParser, UntrustedProjectError, VersionLoader, find_project_root, script_loader, version_loader
from uvtask.executor import command_executor
from uvtask.hooks import hook_discoverer
from uvtask.parser import ArgumentParserBuilder, ArgvParser
from uvtask.text import CommandMatcher, sanitize_terminal_text
from uvtask.types import ArgumentError, OptionsMapping, ScriptsMapping

if TYPE_CHECKING:
    from uvtask.formatters import CustomArgumentParser


class CliApplication:
    def __init__(
        self,
        script_loader: ScriptLoader,
        version_loader: VersionLoader,
        parser_builder: ArgumentParserBuilder,
        argv_parser: ArgvParser,
        command_validator: CommandValidator,
        command_builder: CommandBuilder,
        help_handler: HelpCommandHandler,
        executor_orchestrator: CommandExecutorOrchestrator,
    ):
        self._script_loader = script_loader
        self._version_loader = version_loader
        self._parser_builder = parser_builder
        self._argv_parser = argv_parser
        self._command_validator = command_validator
        self._command_builder = command_builder
        self._help_handler = help_handler
        self._executor_orchestrator = executor_orchestrator

    def run(self) -> None:
        info_option = self._argv_parser.info_option()
        if info_option in ("version", "completion"):
            self._parser_builder.build_main_parser().parse_args()

        project_root = self._find_project_root(info_option)
        # Scripts are written relative to the project, so they run from its root.
        chdir(project_root)
        if info_option == "migrate":
            self._migrate()
            return

        scripts, script_descriptions, options = self._load_scripts()
        self._validate_reserved_commands(scripts)

        def build_parser() -> CustomArgumentParser:
            parser = self._parser_builder.build_main_parser()
            self._parser_builder.add_subparsers(parser, scripts, script_descriptions)
            return parser

        command_name, script_args, quiet_count, verbose_count, no_hooks = self._argv_parser.parse_global_options(scripts)

        if not command_name:
            self._warn_unknown_keys()
            command_name = self._get_command_from_argparse(build_parser())

        if command_name == "help":
            self._warn_unknown_keys(script_args[:1] or None)
            self._help_handler.handle_help(script_args[0] if script_args else None, scripts, script_descriptions, build_parser(), options)

        self._command_validator.validate_exists(command_name, scripts)

        script = scripts.get(command_name)
        if script is None:
            # This should never happen after validate_exists, but type checker needs this
            self._command_validator.validate_exists(command_name, scripts)
            return

        pre_hooks, post_hooks = ([], []) if no_hooks else hook_discoverer.discover(command_name, scripts)

        main_commands = self._build_commands(script, script_args, scripts, command_name, not no_hooks, options)
        pre_steps = self._build_hooks(pre_hooks, script_args, scripts, command_name, options)
        post_steps = self._build_hooks(post_hooks, script_args, scripts, command_name, options)
        if quiet_count < 2:
            self._warn_unknown_keys({command_name, *script_names([*pre_steps, *main_commands, *post_steps])})

        self._executor_orchestrator.execute(command_name, main_commands, pre_steps, post_steps, quiet_count, verbose_count, options)

    def _migrate(self) -> None:
        from uvtask.migration import MigrationError, migrate  # noqa: PLC0415

        parser = self._parser_builder.build_main_parser()
        args = parser.parse_args()
        if args.migrate is None:
            parser.error("argument --write: needs --migrate")
        preference_manager.set_preference_from_string(args.color)
        try:
            migrate(args.migrate, args.write)
        except MigrationError as error:
            print(f"{color_service.bold_red('error')}: {sanitize_terminal_text(str(error))}", file=stderr)
            exit(1)
        except (OSError, ValueError) as error:
            self._exit_with_config_error(error)

    def complete(self, current: str, words: list[str]) -> None:
        """Print what can be typed in place of the current word, given the words before it."""
        from uvtask.completion import Completer, print_candidates  # noqa: PLC0415

        scripts: ScriptsMapping = {}
        descriptions: dict[str, str] = {}
        options: OptionsMapping = {}
        try:
            project_root = find_project_root(getcwd())
            if project_root is not None:
                chdir(project_root)
                scripts, descriptions = self._script_loader.load_scripts_with_descriptions()
                options = self._script_loader.load_options()
        except (OSError, UntrustedProjectError, ValueError):
            pass  # Running a command reports it. Here it would end up in the middle of the prompt.
        print_candidates(Completer(self._parser_builder).complete(current, words, scripts, descriptions, options))

    def _find_project_root(self, info_option: str | None) -> str:
        try:
            project_root = find_project_root(getcwd())
            message = "Error: pyproject.toml not found in current directory or any parent directory!"
        except UntrustedProjectError as error:
            project_root = None
            message = (
                f"{color_service.bold_red('error')}: {sanitize_terminal_text(str(error))}\n  If you trust it, run uvtask from the directory that holds it."
            )
        if project_root is not None:
            return project_root
        if info_option == "help":
            self._print_help_without_project()
        print(message, file=stderr)
        exit(1)

    def _load_scripts(self) -> tuple[ScriptsMapping, dict[str, str], OptionsMapping]:
        try:
            return *self._script_loader.load_scripts_with_descriptions(), self._script_loader.load_options()
        except (TOMLDecodeError, UnicodeDecodeError, ValueError) as error:
            self._exit_with_config_error(error)

    def _build_commands(
        self,
        script: str | list[str],
        script_args: list[str],
        scripts: ScriptsMapping,
        command_name: str,
        with_hooks: bool,
        options: OptionsMapping,
    ) -> list[Step]:
        try:
            return self._command_builder.build_commands(script, script_args, scripts, command_name, with_hooks, options)
        except ValueError as error:
            self._exit_with_config_error(error)
        except ArgumentError as error:
            self._exit_with_argument_error(error)

    def _build_hooks(self, hooks: list[str], script_args: list[str], scripts: ScriptsMapping, command_name: str, options: OptionsMapping) -> list[Step]:
        try:
            return self._command_builder.build_hooks(hooks, scripts, command_name, options, script_args)
        except ValueError as error:
            self._exit_with_config_error(error)
        except ArgumentError as error:
            self._exit_with_argument_error(error)

    @staticmethod
    def _exit_with_argument_error(error: ArgumentError) -> NoReturn:
        print(f"{color_service.bold_red('error')}: {sanitize_terminal_text(str(error))}", file=stderr)
        exit(1)

    def _warn_unknown_keys(self, names: Collection[str] | None = None) -> None:
        """Report ignored keys, which are often typos, in the given scripts or in all of them."""
        for name, keys in self._script_loader.load_unknown_keys().items():
            if names is not None and name not in names:
                continue
            for key in keys:
                similar = CommandMatcher().find_similar(key, [*ScriptValueParser.KNOWN_KEYS])
                tip = f"; did you mean '{color_service.yellow(similar)}'?" if similar else ""
                script, unknown = (color_service.yellow(sanitize_terminal_text(text)) for text in (name, key))
                print(f"{color_service.bold_yellow('warning')}: ignoring unknown key '{unknown}' in script '{script}'{tip}", file=stderr)

    @staticmethod
    def _exit_with_config_error(error: Exception) -> NoReturn:
        print(f"{color_service.bold_red('error')}: invalid pyproject.toml: {sanitize_terminal_text(str(error))}", file=stderr)
        exit(1)

    def _print_help_without_project(self) -> None:
        parser = self._parser_builder.build_main_parser()
        self._parser_builder.add_subparsers(parser, {}, {})
        parser.parse_args()

    @staticmethod
    def _validate_reserved_commands(scripts: ScriptsMapping) -> None:
        if "help" in scripts:
            error_text = color_service.bold_red("error")
            print(
                f"{error_text}: '{color_service.yellow('help')}' is a reserved command and cannot be used as a script name",
                file=stderr,
            )
            exit(1)

    @staticmethod
    def _get_command_from_argparse(parser: CustomArgumentParser) -> str:
        try:
            args = parser.parse_args()
            if not hasattr(args, "command") or not args.command:
                parser.print_help()
                exit(1)
            return args.command
        except SystemExit:
            raise
        except Exception:
            parser.print_help()
            exit(1)


app = CliApplication(
    script_loader,
    version_loader,
    ArgumentParserBuilder(version_loader),
    ArgvParser(),
    CommandValidator(),
    CommandBuilder(),
    HelpCommandHandler(),
    CommandExecutorOrchestrator(command_executor),
)


def main() -> None:
    if len(argv) > 1 and argv[1].startswith("--complete="):
        app.complete(argv[1].split("=", 1)[1], argv[2:])
    else:
        app.run()
