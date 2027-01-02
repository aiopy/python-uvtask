from __future__ import annotations

import os
import re
from tomllib import loads
from typing import TYPE_CHECKING, ClassVar, Literal

from uvtask.types import OptionsMapping, ScriptArgument, ScriptOptions, ScriptsMapping, ShellCommand

if TYPE_CHECKING:
    from pathlib import Path

MAX_PYPROJECT_BYTES = 5 * 1024 * 1024

# What can stand between braces in a command.
_PLACEHOLDER_NAME = re.compile(r"[A-Za-z_][\w-]*", re.ASCII)


class PyProjectReader:
    def __init__(self, path: str | Path, max_bytes: int = MAX_PYPROJECT_BYTES):
        self._path = path
        self._max_bytes = max_bytes
        self._cache: dict | None = None

    def exists(self) -> bool:
        return os.path.isfile(self._path)

    def read(self) -> dict:
        if self._cache is not None:
            return self._cache

        try:
            with open(self._path, "rb") as file:
                content = file.read(self._max_bytes + 1)
        except OSError:
            return {}

        if len(content) > self._max_bytes:
            raise ValueError(f"{self._path} is larger than {self._max_bytes} bytes")

        self._cache = loads(content.decode())
        return self._cache


# Quoted text and escaped characters are matched first, so that they are left as they are.
_LINE_BREAK = re.compile(r"""('[^']*'|"(?:\\.|[^"\\])*"|\\[^\n])|(?:\\\n|(?:(?<!\S)#[^\n]*)?(?:\n|\Z))""", re.DOTALL)


def _join_lines(command: str) -> str:
    """Make one command of several lines and leave out the comments, as Poe the Poet does with `cmd`."""
    if "\n" not in command.strip():
        return command
    return _LINE_BREAK.sub(lambda match: match[1] or " ", command).strip()


class ScriptValueParser:
    # The names after the first one are those of Poe the Poet.
    COMMAND_KEYS: ClassVar[tuple[str, ...]] = ("command", "cmd", "shell", "sequence")
    DESCRIPTION_KEYS: ClassVar[tuple[str, ...]] = ("description", "help")
    KNOWN_KEYS: ClassVar[tuple[str, ...]] = (*COMMAND_KEYS, *DESCRIPTION_KEYS, "env", "cwd", "parallel", "ignore_fail", "args")
    ARGUMENT_KEYS: ClassVar[tuple[str, ...]] = ("default", "description", "choices")

    @staticmethod
    def unknown_keys(script_value: object) -> list[str]:
        if not isinstance(script_value, dict):
            return []
        known = ScriptValueParser.KNOWN_KEYS
        return [key for key in script_value if key not in known or (key == "ignore_fail" and not script_value.get("parallel"))]

    @staticmethod
    def _parse_text(script_name: str, key: str, value: object) -> ShellCommand:
        """Read a `cmd` or `shell` key, whose value is never the name of a script."""
        if not isinstance(value, str):
            raise ValueError(f"Invalid script value for '{script_name}': '{key}' must be a string")
        return ShellCommand(_join_lines(value) if key == "cmd" else value)

    @staticmethod
    def _parse_entry(script_name: str, entry: object) -> str:
        if isinstance(entry, str):
            return entry
        if isinstance(entry, dict) and len(entry) == 1:
            ((key, value),) = entry.items()
            if key in ("cmd", "shell"):
                return ScriptValueParser._parse_text(script_name, key, value)
        raise ValueError(f"Invalid script value for '{script_name}': list entries must be strings, or tables with only 'cmd' or 'shell'")

    @staticmethod
    def _parse_command(script_name: str, cmd_value: object) -> str | list[str]:
        if isinstance(cmd_value, str):
            return cmd_value
        if isinstance(cmd_value, list):
            return [ScriptValueParser._parse_entry(script_name, entry) for entry in cmd_value]
        raise ValueError(f"Invalid script value for '{script_name}': expected a string or a list of strings")

    @staticmethod
    def _find_key(script_name: str, script_value: dict, keys: tuple[str, ...]) -> str | None:
        """Return the one of these keys that the script sets, as they all mean the same."""
        found = [key for key in keys if key in script_value]
        if len(found) > 1:
            raise ValueError(f"Invalid script value for '{script_name}': use only one of '{found[0]}' and '{found[1]}'")
        return found[0] if found else None

    @staticmethod
    def _parse_table_command(script_name: str, script_value: dict) -> str | list[str]:
        keys = ScriptValueParser.COMMAND_KEYS
        if isinstance(script_value.get("parallel"), list):
            keys = (*keys, "parallel")
        key = ScriptValueParser._find_key(script_name, script_value, keys)
        if key is None:
            raise ValueError(f"Invalid script value for '{script_name}': table is missing a 'command' key")
        value = script_value[key]
        if key in ("cmd", "shell"):
            return ScriptValueParser._parse_text(script_name, key, value)
        if key == "sequence" and not isinstance(value, list):
            raise ValueError(f"Invalid script value for '{script_name}': 'sequence' must be a list")
        return ScriptValueParser._parse_command(script_name, value)

    @staticmethod
    def parse(script_name: str, script_value: str | list | dict) -> tuple[str | list[str], str]:
        if isinstance(script_value, str | list):
            return ScriptValueParser._parse_command(script_name, script_value), ""
        if isinstance(script_value, dict):
            command = ScriptValueParser._parse_table_command(script_name, script_value)
            key = ScriptValueParser._find_key(script_name, script_value, ScriptValueParser.DESCRIPTION_KEYS)
            description = script_value[key] if key else ""
            if not isinstance(description, str):
                raise ValueError(f"Invalid script value for '{script_name}': '{key}' must be a string")
            return command, description
        raise ValueError(f"Invalid script value for '{script_name}': expected a string, a list of strings, or a table")

    @staticmethod
    def _parse_ignore_fail(script_name: str, script_value: dict) -> Literal["return_zero", "return_non_zero"] | None:
        value = script_value.get("ignore_fail", False)
        if value is False:
            return None
        if value is True or value == "return_zero":
            return "return_zero"
        if value == "return_non_zero":
            return "return_non_zero"
        raise ValueError(f"Invalid script value for '{script_name}': 'ignore_fail' must be true, false, \"return_zero\" or \"return_non_zero\"")

    @staticmethod
    def parse_options(script_name: str, script_value: object) -> ScriptOptions:
        if not isinstance(script_value, dict):
            return ScriptOptions()
        env = script_value.get("env", {})
        if not isinstance(env, dict) or not all(isinstance(value, str) for value in env.values()):
            raise ValueError(f"Invalid script value for '{script_name}': 'env' must be a table of strings")
        for name, value in env.items():
            if not name or "=" in name or "\0" in name + value:
                raise ValueError(f"Invalid script value for '{script_name}': '{name}' cannot be set as an environment variable")
        cwd = script_value.get("cwd")
        if cwd is not None and (not isinstance(cwd, str) or not cwd or "\0" in cwd):
            raise ValueError(f"Invalid script value for '{script_name}': 'cwd' must be the path of a directory")
        parallel = script_value.get("parallel", False)
        if not isinstance(parallel, bool | list):
            raise ValueError(f"Invalid script value for '{script_name}': 'parallel' must be true, false or a list")
        if parallel is True and not any(isinstance(script_value.get(key), list) for key in ("command", "sequence")):
            raise ValueError(f"Invalid script value for '{script_name}': 'parallel' needs a list of commands")
        ignore_fail = ScriptValueParser._parse_ignore_fail(script_name, script_value) if parallel is not False else None
        arguments = ScriptValueParser._parse_arguments(script_name, script_value.get("args", {}))
        return ScriptOptions(env, cwd, parallel is not False, ignore_fail, arguments)

    @staticmethod
    def _parse_arguments(script_name: str, arguments: object) -> dict[str, ScriptArgument]:
        if not isinstance(arguments, dict):
            raise ValueError(f"Invalid script value for '{script_name}': 'args' must be a table")
        return {name: ScriptValueParser._parse_argument(script_name, name, value) for name, value in arguments.items()}

    @staticmethod
    def _parse_argument(script_name: str, name: str, value: object) -> ScriptArgument:
        prefix = f"Invalid script value for '{script_name}': argument '{name}'"
        if not _PLACEHOLDER_NAME.fullmatch(name):
            raise ValueError(f"{prefix} must have a name of letters, digits, dashes and underscores")
        if isinstance(value, str):
            return ScriptArgument(value)
        if not isinstance(value, dict):
            raise ValueError(f"{prefix} must be a default value or a table")
        if unknown := [key for key in value if key not in ScriptValueParser.ARGUMENT_KEYS]:
            raise ValueError(f"{prefix} has an unknown key '{unknown[0]}'")
        default, description, choices = value.get("default"), value.get("description", ""), value.get("choices", [])
        if not isinstance(default, str | None) or not isinstance(description, str):
            raise ValueError(f"{prefix} must have strings in 'default' and 'description'")
        if not isinstance(choices, list) or not all(isinstance(choice, str) for choice in choices):
            raise ValueError(f"{prefix} must have a list of strings in 'choices'")
        if choices and default is not None and default not in choices:
            raise ValueError(f"{prefix} has a default that is not one of its choices")
        return ScriptArgument(default, description, tuple(choices))


def _require_table(value: object, name: str) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"'{name}' must be a table")
    return value


class UntrustedProjectError(Exception):
    """The closest pyproject.toml is in a parent directory and belongs to another user."""


def _trusted_owners() -> set[int] | None:
    """Return the user ids whose files we accept, or None where files have no numeric owner."""
    if not hasattr(os, "geteuid"):
        return None
    user = os.geteuid()
    owners = {0, user}
    sudo_user = os.environ.get("SUDO_UID", "")
    if user == 0 and sudo_user.isdecimal():
        owners.add(int(sudo_user))
    return owners


def _has_trusted_owner(path: str) -> bool:
    owners = _trusted_owners()
    # lstat covers the link itself: a link to one of our own files can still be someone else's.
    return owners is None or {os.stat(path).st_uid, os.lstat(path).st_uid} <= owners


def find_project_root(start: str | Path) -> str | None:
    """Return the closest directory, from start upwards, that has a pyproject.toml.

    The user chose the start directory but not its parents. In a shared one such as /tmp,
    anybody can leave a manifest, so a file found there must belong to the user or to root.
    """
    start = directory = os.fspath(start)
    while not os.path.isfile(manifest := os.path.join(directory, "pyproject.toml")):
        parent = os.path.dirname(directory)
        if parent == directory:
            return None
        directory = parent
    if directory != start and not _has_trusted_owner(manifest):
        raise UntrustedProjectError(f"{manifest} belongs to another user")
    return directory


class RunScriptSectionReader:
    @staticmethod
    def get_run_script_section(tool_section: dict) -> dict:
        uvtask_section = _require_table(tool_section.get("uvtask", {}), "tool.uvtask")
        if "run-script" in uvtask_section:
            return _require_table(uvtask_section["run-script"], "tool.uvtask.run-script")
        return _require_table(tool_section.get("run-script", {}), "tool.run-script")


class ScriptLoader:
    def __init__(
        self,
        reader: PyProjectReader,
        script_parser: ScriptValueParser,
        section_reader: RunScriptSectionReader,
    ):
        self._reader = reader
        self._parser = script_parser
        self._section_reader = section_reader

    def load_scripts(self) -> dict[str, str]:
        if not self._reader.exists():
            return {}
        data = self._reader.read()
        tool_section = _require_table(data.get("tool", {}), "tool")
        run_script = self._section_reader.get_run_script_section(tool_section)
        # Convert all to strings for backward compatibility
        scripts = {}
        for script_name, script_value in run_script.items():
            command, _ = self._parser.parse(script_name, script_value)
            if isinstance(command, list):
                scripts[script_name] = command[0] if command else ""
            else:
                scripts[script_name] = command
        return scripts

    def load_scripts_with_descriptions(
        self,
    ) -> tuple[ScriptsMapping, dict[str, str]]:
        if not self._reader.exists():
            return {}, {}

        data = self._reader.read()
        tool_section = _require_table(data.get("tool", {}), "tool")
        run_script = self._section_reader.get_run_script_section(tool_section)

        scripts: dict[str, str | list[str]] = {}
        descriptions: dict[str, str] = {}

        for script_name, script_value in run_script.items():
            command, description = self._parser.parse(script_name, script_value)
            scripts[script_name] = command
            descriptions[script_name] = description

        return scripts, descriptions

    def _run_script_section(self) -> dict:
        tool_section = _require_table(self._reader.read().get("tool", {}), "tool")
        return self._section_reader.get_run_script_section(tool_section)

    def load_options(self) -> OptionsMapping:
        variables = self._load_variables()
        return {name: self._parser.parse_options(name, value)._replace(variables=variables) for name, value in self._run_script_section().items()}

    def _load_variables(self) -> dict[str, str]:
        tool_section = _require_table(self._reader.read().get("tool", {}), "tool")
        uvtask_section = _require_table(tool_section.get("uvtask", {}), "tool.uvtask")
        variables = _require_table(uvtask_section.get("vars", {}), "tool.uvtask.vars")
        for name, value in variables.items():
            if not _PLACEHOLDER_NAME.fullmatch(name):
                raise ValueError(f"'{name}' in tool.uvtask.vars must have a name of letters, digits, dashes and underscores")
            if not isinstance(value, str):
                raise ValueError(f"'{name}' in tool.uvtask.vars must be a string")
        return variables

    def load_unknown_keys(self) -> dict[str, list[str]]:
        """Return the keys that each script sets and uvtask does not know."""
        return {name: keys for name, value in self._run_script_section().items() if (keys := self._parser.unknown_keys(value))}


class VersionLoader:
    def __init__(self, reader: PyProjectReader):
        self._reader = reader

    def get_version(self) -> str:
        if not self._reader.exists():
            return "unknown"
        data = self._reader.read()
        return data.get("project", {}).get("version", "unknown")

    def get_package_version(self) -> str:
        # importlib.metadata pulls in the email package, so it is only loaded for --version.
        from importlib.metadata import PackageNotFoundError, version  # noqa: PLC0415

        try:
            return version("uvtask")
        except PackageNotFoundError:
            return "unknown"


pyproject_reader = PyProjectReader("pyproject.toml")

script_loader = ScriptLoader(
    reader=pyproject_reader,
    script_parser=ScriptValueParser(),
    section_reader=RunScriptSectionReader(),
)
version_loader = VersionLoader(pyproject_reader)
