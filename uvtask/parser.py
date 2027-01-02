from __future__ import annotations

from sys import argv
from typing import TYPE_CHECKING

from uvtask.colors import preference_manager
from uvtask.config import VersionLoader
from uvtask.hooks import argv_hook_flag_parser
from uvtask.text import sanitize_terminal_text
from uvtask.types import ScriptsMapping

if TYPE_CHECKING:
    from uvtask.formatters import CustomArgumentParser

COLOR_CHOICES = ("auto", "always", "never")
MIGRATION_TOOLS = ("just",)


def _is_short_flags(arg: str, last: str = "") -> bool:
    """Whether arg is a group of -q and -v flags that ends with the given letter, such as -qvh."""
    flags = arg[1:].removesuffix(last)
    return arg.startswith("-") and arg.endswith(last) and len(arg) > 1 and not flags.strip("qv")


class ArgvParser:
    def __init__(self, argv_list: list[str] | None = None):
        self._argv = argv_list if argv_list is not None else argv

    def info_option(self) -> str | None:
        """Return "help", "version", "completion" or "migrate" when that option comes before any command name."""
        skip_next = False
        for arg in self._argv[1:]:
            if skip_next:
                skip_next = False
            elif arg.split("=", 1)[0] == "--completion":
                return "completion"
            elif arg.split("=", 1)[0] in ("--migrate", "--write"):
                return "migrate"
            elif arg == "--color":
                skip_next = True
            elif arg == "--help" or _is_short_flags(arg, "h"):
                return "help"
            elif arg == "--version" or _is_short_flags(arg, "V"):
                return "version"
            elif not arg.startswith("-"):
                return None
        return None

    @staticmethod
    def _count_flags(arg: str) -> tuple[int, int]:
        if arg == "--quiet":
            return 1, 0
        if arg == "--verbose":
            return 0, 1
        if _is_short_flags(arg):
            return arg.count("q"), arg.count("v")
        return 0, 0

    @staticmethod
    def _set_color(value: str) -> bool:
        if value.lower() not in COLOR_CHOICES:
            return False
        preference_manager.set_preference_from_string(value)
        return True

    def parse_global_options(self, scripts: ScriptsMapping) -> tuple[str | None, list[str], int, int, bool]:
        """Split argv into our own options, the command name and the arguments to forward.

        The command name is None when argv has to be handled by argparse instead: no command
        was given, help or version was requested, or an option is not valid. Nothing may run
        in those cases, so a later argument is never picked up as the command.
        """
        global_args: list[str] = []
        quiet_count = 0
        verbose_count = 0
        args = self._argv[1:]
        i = 0

        while i < len(args):
            arg = args[i]
            i += 1
            quiet, verbose = self._count_flags(arg)
            if quiet or verbose:
                quiet_count += quiet
                verbose_count += verbose
            elif arg in argv_hook_flag_parser.FLAGS:
                global_args.append(arg)
            elif arg == "--color" and i < len(args) and self._set_color(args[i]):
                i += 1
            elif arg in scripts or not arg.startswith("-"):
                return arg, args[i:], quiet_count, verbose_count, argv_hook_flag_parser.parse_no_hooks(global_args)
            elif arg != "--" and not (arg.startswith("--color=") and self._set_color(arg.split("=", 1)[1])):
                break

        return None, [], quiet_count, verbose_count, argv_hook_flag_parser.parse_no_hooks(global_args)


class ArgumentParserBuilder:
    def __init__(self, version_loader: VersionLoader):
        self._version_loader = version_loader

    def build_main_parser(self) -> CustomArgumentParser:
        # argparse is only needed for help, --version and usage errors, never to run a script.
        from uvtask.completion import SHELL_SCRIPTS, CompletionAction  # noqa: PLC0415
        from uvtask.formatters import CustomArgumentParser, LazyVersionAction  # noqa: PLC0415

        parser = CustomArgumentParser(
            prog="uvtask",
            description="An extremely fast Python task runner.",
            epilog="Use `uvtask help` for more details.",
            allow_abbrev=False,
        )

        parser.add_argument(
            "-q",
            "--quiet",
            action="count",
            default=0,
            help="Use quiet output",
        )
        parser.add_argument(
            "-v",
            "--verbose",
            action="count",
            default=0,
            help="Use verbose output",
        )
        parser.add_argument(
            "--no-hooks",
            "--ignore-scripts",
            dest="no_hooks",
            action="store_true",
            help="Skip running pre and post hooks/scripts",
        )
        parser.add_argument(
            "--color",
            choices=COLOR_CHOICES,
            default="auto",
            metavar="COLOR_CHOICE",
            help="Control the use of color in output [possible values: auto, always, never]",
        )
        parser.add_argument(
            "--completion",
            action=CompletionAction,
            choices=tuple(SHELL_SCRIPTS),
            metavar="<SHELL>",
            help=f"Print the script that sets up tab completion [possible values: {', '.join(SHELL_SCRIPTS)}]",
        )
        parser.add_argument(
            "--migrate",
            choices=MIGRATION_TOOLS,
            metavar="<TOOL>",
            help=f"Print the scripts that replace the tasks of another tool [possible values: {', '.join(MIGRATION_TOOLS)}]",
        )
        parser.add_argument(
            "--write",
            action="store_true",
            help="With --migrate, add the scripts to pyproject.toml",
        )
        parser.add_argument(
            "-V",
            "--version",
            action=LazyVersionAction,
            get_version=self._version_loader.get_package_version,
        )

        return parser

    def add_subparsers(self, parser: CustomArgumentParser, scripts: ScriptsMapping, script_descriptions: dict[str, str]) -> None:
        subparsers = parser.add_subparsers(dest="command", metavar="COMMAND")

        for script_name, script_command in scripts.items():
            if self.is_hook(script_name, scripts):
                continue

            help_text = sanitize_terminal_text(script_descriptions.get(script_name, f"Run {script_name}"))
            # argparse %-formats help strings, and Python 3.14 rejects a malformed one right here.
            subparsers.add_parser(script_name, help=help_text.replace("%", "%%"), description=help_text)

        help_parser = subparsers.add_parser("help", help="Display documentation for a command", description="Display documentation for a command")
        help_parser.add_argument("command_name", nargs="?", help="The command to show help for")

    @staticmethod
    def is_hook(script_name: str, all_scripts: ScriptsMapping) -> bool:
        for cmd_name in all_scripts.keys():
            if cmd_name == script_name:
                continue
            if script_name in (f"pre-{cmd_name}", f"post-{cmd_name}"):
                return True
            if script_name in (f"pre{cmd_name}", f"post{cmd_name}"):
                return True
        return False
