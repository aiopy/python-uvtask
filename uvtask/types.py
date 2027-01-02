from collections.abc import Mapping
from typing import NamedTuple

ScriptsMapping = Mapping[str, str | list[str]]


class ScriptOptions(NamedTuple):
    """How a script runs, apart from its commands."""

    env: Mapping[str, str] = {}
    cwd: str | None = None


OptionsMapping = Mapping[str, ScriptOptions]
