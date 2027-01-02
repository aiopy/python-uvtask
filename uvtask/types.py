from collections.abc import Mapping
from typing import NamedTuple

ScriptsMapping = Mapping[str, str | list[str]]


class ShellCommand(str):
    """A command that is never the name of another script, even if one is called the same."""


class ScriptArgument(NamedTuple):
    """A named argument of a script. Without a default, it is required."""

    default: str | None = None
    description: str = ""
    choices: tuple[str, ...] = ()


class ScriptOptions(NamedTuple):
    """How a script runs, apart from its commands."""

    env: Mapping[str, str] = {}
    cwd: str | None = None
    parallel: bool = False
    args: Mapping[str, ScriptArgument] = {}
    # The same for every script of the project.
    variables: Mapping[str, str] = {}


OptionsMapping = Mapping[str, ScriptOptions]


class ArgumentError(Exception):
    """The arguments given on the command line do not suit the script."""
