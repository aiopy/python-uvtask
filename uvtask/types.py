from collections.abc import Mapping
from typing import NamedTuple

ScriptsMapping = Mapping[str, str | list[str]]


class ScriptOptions(NamedTuple):
    """How a script runs, apart from its commands."""

    env: Mapping[str, str] = {}
    cwd: str | None = None
    parallel: bool = False


OptionsMapping = Mapping[str, ScriptOptions]
