"""Named arguments and variables. Only loaded for the scripts that can use them."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from shlex import quote
from sys import platform

from uvtask.types import ArgumentError, ScriptArgument

# Without any of these characters, a value is the same text in every quoting context of a shell.
_SAFE_IN_SH = re.compile(r"[\w@%+=:,./-]+", re.ASCII)


def _take_value(name: str, inline: str | None, following: list[str]) -> str:
    if inline is not None:
        return inline
    # The next option is never the value, or a forgotten one would shift the rest.
    if not following or following[0].startswith("--"):
        raise ArgumentError(f"--{name} needs a value; if it starts with two dashes, write --{name}=VALUE")
    return following.pop(0)


def bind_arguments(
    script_name: str, declared: Mapping[str, ScriptArgument], script_args: Iterable[str], inherited: Mapping[str, str]
) -> tuple[dict[str, str], list[str]]:
    """Return the value of each declared argument and the arguments left to forward.

    A value given to the script wins over the one of the script that leads to it, and that one
    over the default.
    """
    given: dict[str, str] = {}
    forwarded: list[str] = []
    pending = list(script_args)
    while pending:
        arg = pending.pop(0)
        if arg == "--":
            forwarded += [arg, *pending]
            break
        option, separator, value = arg.partition("=")
        name = option[2:]
        if option.startswith("--") and name in declared:
            given[name] = _take_value(name, value if separator else None, pending)
        else:
            forwarded.append(arg)

    defaults = {name: argument.default for name, argument in declared.items() if argument.default is not None}
    values = {name: value for name, value in {**defaults, **inherited, **given}.items() if name in declared}
    if missing := [f"--{name}" for name in declared if name not in values]:
        raise ArgumentError(f"'{script_name}' needs {', '.join(missing)}")
    for name, value in values.items():
        choices = declared[name].choices
        if choices and value not in choices:
            raise ArgumentError(f"'{value}' is not a valid --{name} for '{script_name}'; choose one of: {', '.join(choices)}")
    return values, forwarded


# What ends the contexts where no other character has a meaning.
_VERBATIM_ENDS = {"'": "'", "#": "\n"}


def _opens_sh_context(text: str, i: int, state: str) -> bool:
    if text[i] in '"`':
        return True
    if state == '"':
        return False
    return text[i] in "'(" or (text[i] == "#" and (i == 0 or text[i - 1] in " \t\n;&|("))


def _sh_contexts(text: str) -> list[str]:
    """Return the innermost open quote, substitution or comment at each character, as sh reads it."""
    contexts: list[str] = []
    stack = [""]
    while (i := len(contexts)) < len(text):
        state = stack[-1]
        length = 1
        if state in _VERBATIM_ENDS:
            if text[i] == _VERBATIM_ENDS[state]:
                stack.pop()
        elif text[i] == "\\":
            length = 2
        elif text.startswith("$(", i):
            stack.append("(")
            length = 2
        elif text[i] == state or (text[i] == ")" and state == "("):
            stack.pop()
        elif _opens_sh_context(text, i, state):
            stack.append(text[i])
        contexts += [state] * length
    return contexts


class _ShRenderer:
    """Passes values that need quotes through shell variables.

    The shell never runs what a variable expands to. So even where the context is misread, as in
    a here document, a value can lose its exact spaces but not turn into a command.
    """

    def __init__(self, text: str):
        self._contexts = _sh_contexts(text)
        self._names: dict[str, str] = {}

    def value(self, value: str, start: int, _end: int) -> str:
        if _SAFE_IN_SH.fullmatch(value):
            return value
        variable = "${" + self._names.setdefault(value, f"uvtask_arg{len(self._names) + 1}") + "}"
        context = self._contexts[start]
        if context == '"':
            return variable
        return f"'\"{variable}\"'" if context == "'" else f'"{variable}"'

    def finish(self, command: str) -> str:
        return "".join(f"{name}={quote(value)}; " for value, name in self._names.items()) + command


class _CmdRenderer:
    """Quotes values for cmd.exe, whose variables are expanded before it looks for commands."""

    def __init__(self, text: str):
        self._text = text

    def _is_quoted(self, position: int) -> bool:
        quoted = False
        i = 0
        while i < position:
            if self._text[i] == "^" and not quoted:
                i += 1
            elif self._text[i] == '"':
                quoted = not quoted
            i += 1
        return quoted

    def value(self, value: str, start: int, end: int) -> str:
        from uvtask.commands import escape_for_cmd, quote_for_cmd  # noqa: PLC0415

        if not self._is_quoted(start):
            return quote_for_cmd(value)
        return escape_for_cmd(value, before_quote=self._text.startswith('"', end))

    @staticmethod
    def finish(command: str) -> str:
        return command


def _replace(text: str, names: Iterable[str], replacement: Callable[[re.Match[str]], str]) -> str:
    # ${name} belongs to the shell, and {{name}} to other programs such as docker.
    alternatives = "|".join(map(re.escape, names))
    return re.sub(rf"(?<![${{]){{({alternatives})}}(?!}})", replacement, text) if alternatives else text


def expand_variables(text: str, variables: Mapping[str, str], values: Iterable[str]) -> str:
    """Replace the variables, except the ones with the name of an argument."""
    return _replace(text, [name for name in variables if name not in values], lambda match: variables[match[1]])


def render(text: str, variables: Mapping[str, str], values: Mapping[str, str], forwarded: str) -> str:
    """Return the command with its placeholders replaced and the forwarded arguments at the end.

    Variables come from pyproject.toml, so they are part of the command. The values of the
    arguments do not, and they are quoted.
    """
    # Variables go first because the quotes they hold decide how the arguments are quoted.
    # The arguments are replaced in a single pass, so a value that looks like a placeholder stays.
    text = expand_variables(text, variables, values).strip()
    renderer = _CmdRenderer(text) if platform == "win32" else _ShRenderer(text)
    command = _replace(text, values, lambda match: renderer.value(values[match[1]], *match.span()))
    return renderer.finish(f"{command} {forwarded}".strip())
