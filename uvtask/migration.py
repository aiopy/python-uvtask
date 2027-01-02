"""Brings the tasks of another tool to pyproject.toml. Only loaded by `uvtask --migrate`."""

from __future__ import annotations

import json
import os
import re
import sys
from shutil import which
from subprocess import run  # nosec B404
from tomllib import TOMLDecodeError, loads
from typing import Any

from uvtask.colors import color_service
from uvtask.config import RunScriptSectionReader
from uvtask.justfile import OTHER_SYSTEMS, Conversion, JustfileConverter
from uvtask.text import sanitize_terminal_text

_MANIFEST = "pyproject.toml"
_MAX_LINE = 120
_BARE_KEY = re.compile(r"[\w-]+", re.ASCII)
_TABLE_HEADER = re.compile(r"^[ \t]*\[", re.MULTILINE)
_JUST_ATTRIBUTES = re.compile(r"^\[([^\]\n]+)\]", re.MULTILINE)


class MigrationError(Exception):
    """The tasks cannot be read or written."""


def _format_key(key: str) -> str:
    return key if _BARE_KEY.fullmatch(key) else _format_string(key)


def _format_string(text: str) -> str:
    if "\n" not in text:
        # Without escapes it reads like the command that runs.
        if ('"' in text or "\\" in text) and "'" not in text and text.isprintable():
            return f"'{text}'"
        return json.dumps(text, ensure_ascii=False).replace("\x7f", "\\u007f")
    escaped = "\n".join(json.dumps(line, ensure_ascii=False)[1:-1].replace('\\"', '"') for line in text.split("\n"))
    escaped = escaped.replace("\x7f", "\\u007f").replace('"""', '""\\"')
    # A quote at the end would join the ones that close the string.
    return '"""\n' + (escaped[:-1] + '\\"' if escaped.endswith('"') else escaped) + '"""'


def _format_value(value: Any, wrap: bool = False) -> str:
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, str):
        return _format_string(value)
    if isinstance(value, dict):
        if not value:
            return "{}"
        return "{ " + ", ".join(f"{_format_key(key)} = {_format_value(item, wrap and key == 'command')}" for key, item in value.items()) + " }"
    items = [_format_value(item) for item in value]
    if wrap and len(items) > 1:
        return "[\n" + "".join(f"    {item},\n" for item in items) + "]"
    return f"[{', '.join(items)}]"


def format_entry(name: str, value: Any) -> str:
    """Return the line of TOML that sets the name, with its list of commands split up if it is long."""
    line = f"{_format_key(name)} = {_format_value(value)}"
    return line if len(line) <= _MAX_LINE else f"{_format_key(name)} = {_format_value(value, wrap=True)}"


def format_scripts(scripts: dict[str, dict[str, Any]]) -> list[str]:
    return [format_entry(name, script["command"] if script.keys() == {"command"} else script) for name, script in scripts.items()]


def _merge(data: dict, table: str, values: dict[str, Any]) -> dict:
    key, _, rest = table.partition(".")
    section = data.get(key, {})
    return {**data, key: _merge(section, rest, values) if rest else {**section, **values}}


def insert_entries(content: str, table: str, entries: list[str]) -> str:
    """Add the entries to a table, which is created if it does not exist, and leave the rest as it is."""
    if not entries:
        return content
    block = "".join(f"{entry}\n" for entry in entries)
    added = loads(block)
    expected = _merge(loads(content), table, added)
    separator = "" if not content else "\n" if content.endswith("\n") else "\n\n"
    candidates = [f"{content}{separator}[{table}]\n{block}"]
    header = re.search(rf"^[ \t]*\[[ \t]*{re.escape(table)}[ \t]*\][^\n]*(?:\n|$)", content, re.MULTILINE)
    if header:
        next_header = _TABLE_HEADER.search(content, header.end())
        end = next_header.start() if next_header else len(content)
        # The comments right before a table are about that one.
        end = header.end() + len(re.sub(r"(?:[ \t]*(?:#[^\n]*)?\n)+$", "\n", content[header.end() : end]))
        # At the end of the table if it is easy to find, and otherwise at its start.
        for position in (end, header.end()):
            before = content[:position].rstrip() + "\n"
            after = content[position:]
            candidates.insert(-1, before + block + ("\n" if after.startswith(("[", "#")) else "") + after)
    for candidate in candidates:
        try:
            if loads(candidate) == expected:
                return candidate
        except TOMLDecodeError:
            continue
    raise MigrationError(f"the scripts cannot be added to [{table}] in {_MANIFEST}; run this without --write and paste them yourself")


def _dump_justfile() -> bytes:
    just = which("just")
    if just is None:
        raise MigrationError("just is not installed, and it is what reads the justfile; to borrow it, run `uvx --with rust-just uvtask --migrate just`")
    # It only reads the justfile: nothing in it runs.
    result = run([just, "--unstable", "--dump", "--dump-format", "json"], capture_output=True, check=False)  # nosec B603
    if result.returncode != 0:
        raise MigrationError(f"just cannot read the justfile\n{result.stderr.decode(errors='replace').strip()}")
    return result.stdout


def _read_justfile() -> tuple[dict, list[str]]:
    """Return what just knows about the justfile, and the systems with recipes that it does not show here."""
    try:
        dump = json.loads(_dump_justfile())
        dump["recipes"]
    except (KeyError, TypeError, ValueError) as error:
        raise MigrationError("this version of just does not write JSON that uvtask understands; try a newer one") from error
    try:
        with open(dump.get("source") or "justfile", encoding="utf-8") as file:
            text = file.read()
    except (OSError, UnicodeDecodeError):
        text = ""
    return _restore_order(dump, text), _find_hidden_systems(dump, text)


def _restore_order(dump: dict, text: str) -> dict:
    """Put the recipes, which just sorts by name, in the order of the justfile."""

    def position(name: str) -> int:
        match = re.search(rf"^@?{re.escape(name)}\b(?!-)[^=\n]*(?:=[^\n]*)?:", text, re.MULTILINE)
        return match.start() if match else len(text)

    return {**dump, "recipes": dict(sorted(dump["recipes"].items(), key=lambda item: position(item[0])))}


def _find_hidden_systems(dump: dict, text: str) -> list[str]:
    """Return the systems that some recipes are for, when just has left those recipes out."""
    named = {word.strip() for match in _JUST_ATTRIBUTES.finditer(text) for word in match[1].split(",")}
    seen = {attribute for recipe in dump["recipes"].values() for attribute in recipe.get("attributes", []) if isinstance(attribute, str)}
    return sorted((named & OTHER_SYSTEMS) - seen)


def _print_line(label: str, text: str) -> None:
    print(f"{label}: {sanitize_terminal_text(text)}", file=sys.stderr)


def _print_report(conversion: Conversion, hidden_systems: list[str]) -> None:
    if hidden_systems:
        _print_line(color_service.bold_yellow("warning"), f"recipes for other systems are not here ({', '.join(hidden_systems)}), because just hides them")
    for name, reason in conversion.left_out.items():
        _print_line(color_service.bold_yellow("warning"), f"'{name}' is left out: {reason}")
    for note in conversion.notes:
        _print_line(color_service.bold_teal("note"), note)


def _write(content: str) -> None:
    with open(_MANIFEST, "w", encoding="utf-8", newline="") as file:
        file.write(content)


def migrate(tool: str, write: bool) -> None:
    """Print the scripts for pyproject.toml, or add them to it."""
    with open(_MANIFEST, encoding="utf-8", newline="") as file:
        content = file.read()
    data = loads(content)
    section = data.get("tool", {})
    scripts = RunScriptSectionReader.get_run_script_section(section)
    table = "tool.uvtask.run-script" if "run-script" in section.get("uvtask", {}) else "tool.run-script"
    dump, hidden_systems = _read_justfile()
    conversion = JustfileConverter(dump, os.getcwd(), scripts, section.get("uvtask", {}).get("vars", {})).convert()
    variables = [format_entry(name, value) for name, value in conversion.variables.items()]
    entries = format_scripts(conversion.scripts)

    _print_report(conversion, hidden_systems)
    if not entries:
        raise MigrationError("there is nothing to add")
    if not write:
        blocks = [f"[{name}]\n" + "\n".join(lines) for name, lines in (("tool.uvtask.vars", variables), (table, entries)) if lines]
        sys.stdout.write("\n\n".join(blocks) + "\n")
        _print_line(color_service.bold_teal("note"), f"nothing has changed; to add this to {_MANIFEST}, run `uvtask --migrate {tool} --write`")
        return
    newline = "\r\n" if "\r\n" in content else "\n"
    content = insert_entries(content.replace("\r\n", "\n"), "tool.uvtask.vars", variables)
    _write(insert_entries(content, table, entries).replace("\n", newline))
    print(f"Added {len(entries)} scripts to [{table}] in {_MANIFEST}.")
