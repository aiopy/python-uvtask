from __future__ import annotations

from os import chdir, getcwd
from sys import exit, stderr
from tomllib import TOMLDecodeError
from typing import TYPE_CHECKING, NoReturn

from uvtask.colors import color_service
from uvtask.commands import (
    CommandBuilder,
    CommandExecutorOrchestrator,
    CommandValidator,
    HelpCommandHandler,
    Step,
    UnsupportedArgumentError,
)
from uvtask.config import ScriptLoader, UntrustedProjectError, VersionLoader, find_project_root, script_loader, version_loader
from uvtask.executor import command_executor
from uvtask.hooks import hook_discoverer
from uvtask.parser import ArgumentParserBuilder, ArgvParser
from uvtask.text import sanitize_terminal_text
from uvtask.types import ScriptsMapping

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
        if info_option == "version":
            self._parser_builder.build_main_parser().parse_args()

        project_root = self._find_project_root(info_option)
        # Scripts are written relative to the project, so they run from its root.
        chdir(project_root)

        scripts, script_descriptions = self._load_scripts()
        self._validate_reserved_commands(scripts)

        def build_parser() -> CustomArgumentParser:
            parser = self._parser_builder.build_main_parser()
            self._parser_builder.add_subparsers(parser, scripts, script_descriptions)
            return parser

        command_name, script_args, quiet_count, verbose_count, no_hooks = self._argv_parser.parse_global_options(scripts)

        if not command_name:
            command_name = self._get_command_from_argparse(build_parser())

        if command_name == "help":
            self._help_handler.handle_help(script_args[0] if script_args else None, scripts, script_descriptions, build_parser())

        self._command_validator.validate_exists(command_name, scripts)

        script = scripts.get(command_name)
        if script is None:
            # This should never happen after validate_exists, but type checker needs this
            self._command_validator.validate_exists(command_name, scripts)
            return

        pre_hooks, post_hooks = ([], []) if no_hooks else hook_discoverer.discover(command_name, scripts)

        main_commands = self._build_commands(script, script_args, scripts, command_name, not no_hooks)
        pre_steps = self._build_commands(pre_hooks, [], scripts, command_name)
        post_steps = self._build_commands(post_hooks, [], scripts, command_name)

        self._executor_orchestrator.execute(command_name, main_commands, pre_steps, post_steps, quiet_count, verbose_count)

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

    def _load_scripts(self) -> tuple[ScriptsMapping, dict[str, str]]:
        try:
            return self._script_loader.load_scripts_with_descriptions()
        except (TOMLDecodeError, UnicodeDecodeError, ValueError) as error:
            self._exit_with_config_error(error)

    def _build_commands(
        self,
        script: str | list[str],
        script_args: list[str],
        scripts: ScriptsMapping,
        command_name: str,
        with_hooks: bool = True,
    ) -> list[Step]:
        try:
            return self._command_builder.build_commands(script, script_args, scripts, command_name, with_hooks)
        except ValueError as error:
            self._exit_with_config_error(error)
        except UnsupportedArgumentError as error:
            print(f"{color_service.bold_red('error')}: {error}", file=stderr)
            exit(1)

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
    app.run()
