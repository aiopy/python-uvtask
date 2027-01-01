from __future__ import annotations

import os
from tomllib import loads
from typing import TYPE_CHECKING

from uvtask.types import ScriptsMapping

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


def _require_table(value: object, name: str) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"'{name}' must be a table")
    return value


def find_project_root(start: str | Path) -> str | None:
    """Return the closest directory, from start upwards, that has a pyproject.toml."""
    directory = os.fspath(start)
    while not os.path.isfile(os.path.join(directory, "pyproject.toml")):
        parent = os.path.dirname(directory)
        if parent == directory:
            return None
        directory = parent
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
