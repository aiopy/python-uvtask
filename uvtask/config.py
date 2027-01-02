from __future__ import annotations

import os
from tomllib import loads
from typing import TYPE_CHECKING, ClassVar

from uvtask.types import OptionsMapping, ScriptOptions, ScriptsMapping

if TYPE_CHECKING:
    from pathlib import Path

MAX_PYPROJECT_BYTES = 5 * 1024 * 1024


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


class ScriptValueParser:
    KNOWN_KEYS: ClassVar[tuple[str, ...]] = ("command", "description", "env", "cwd", "parallel")

    @staticmethod
    def unknown_keys(script_value: object) -> list[str]:
        if not isinstance(script_value, dict):
            return []
        return [key for key in script_value if key not in ScriptValueParser.KNOWN_KEYS]

    @staticmethod
    def _parse_command(script_name: str, cmd_value: object) -> str | list[str]:
        if isinstance(cmd_value, str):
            return cmd_value
        if isinstance(cmd_value, list):
            commands: list[str] = []
            for item in cmd_value:
                if not isinstance(item, str):
                    raise ValueError(f"Invalid script value for '{script_name}': list entries must be strings")
                commands.append(item)
            return commands
        raise ValueError(f"Invalid script value for '{script_name}': expected a string or a list of strings")

    @staticmethod
    def parse(script_name: str, script_value: str | list[str] | dict) -> tuple[str | list[str], str]:
        if isinstance(script_value, str | list):
            return ScriptValueParser._parse_command(script_name, script_value), ""
        if isinstance(script_value, dict):
            if "command" not in script_value:
                raise ValueError(f"Invalid script value for '{script_name}': table is missing a 'command' key")
            description = script_value.get("description", "")
            if not isinstance(description, str):
                raise ValueError(f"Invalid script value for '{script_name}': 'description' must be a string")
            return ScriptValueParser._parse_command(script_name, script_value["command"]), description
        raise ValueError(f"Invalid script value for '{script_name}': expected a string, a list of strings, or a table")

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
        if not isinstance(parallel, bool):
            raise ValueError(f"Invalid script value for '{script_name}': 'parallel' must be true or false")
        if parallel and not isinstance(script_value.get("command"), list):
            raise ValueError(f"Invalid script value for '{script_name}': 'parallel' needs a list of commands")
        return ScriptOptions(env, cwd, parallel)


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
        return {name: self._parser.parse_options(name, value) for name, value in self._run_script_section().items()}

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
