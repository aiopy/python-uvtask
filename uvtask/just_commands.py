"""The commands of a justfile, and how uvtask writes them. Only loaded by `uvtask --migrate just`."""

from __future__ import annotations

import os
import re
import shlex
from collections.abc import Collection
from itertools import islice
from typing import Any, NamedTuple, TypeAlias

from uvtask.template import sh_contexts

POSIX_SHELLS = frozenset(("sh", "bash", "dash", "zsh", "ksh"))
PLAIN_WORD = re.compile(r"[\w./:=@+,%-]+", re.ASCII)
# Without any of these, a command means the same in every POSIX shell.
_SHELL_SYNTAX = re.compile(r"[|<>$`*?\[\](){}~;&!#\\]")
POSITIONAL = re.compile(r"\$(?:\{?(\d)\}?|[@*#])")
_FUNCTION = re.compile(r"^\s*(?:function\s|[\w-]+\s*\(\))", re.MULTILINE)
_QUOTES = ("'", '"')
_HERE_DOCUMENT = re.compile(r"(?<!<)<<(?![<=])-?\s*[\"'\\\w]")
# What is safe inside ${NAME-default}, with and without quotes around it.
_PLAIN_DEFAULT = re.compile(r"[\w./:=@+,% -]*", re.ASCII)


class UnsupportedError(Exception):
    """Something in a recipe has no equivalent in uvtask."""


class Variable(NamedTuple):
    name: str
    value: str


class Argument(NamedTuple):
    name: str


class Substitution(NamedTuple):
    """Shell code that gives a value when the command runs."""

    code: str
    # The variable it comes from, which just works out only once, before anything runs.
    name: str = ""


Piece: TypeAlias = "str | Variable | Argument | Substitution"
Pieces: TypeAlias = "list[Piece]"


class Step(NamedTuple):
    """One entry of a script: the name of another one, or a command."""

    pieces: Pieces
    reference: str | None = None
    # The program that runs the command, when it is not the shell of uvtask.
    interpreter: tuple[str, ...] = ()
    # Whether the command reads the forwarded arguments on its own, as "$@".
    reads_arguments: bool = False

    def uses(self, name: str | None) -> bool:
        return self.reads_arguments or any(isinstance(piece, Argument) and piece.name == name for piece in self.pieces)


def constant(pieces: Pieces) -> str | None:
    """Return the text of the pieces, or None if it is not known until the command runs."""
    texts = [piece.value if isinstance(piece, Variable) else piece for piece in pieces]
    return "".join(map(str, texts)) if all(isinstance(text, str) for text in texts) else None


def quote_for_shell(text: str) -> str:
    return "'" + text.replace("'", "'\\''") + "'"


class Context(NamedTuple):
    quote: str
    alone: bool


def find_quotes(pieces: Pieces) -> list[list[str]]:
    """Return the quote that is open at each character of each piece, or an empty text outside of quotes."""
    # What is only known later counts as one letter.
    texts = [text if (text := constant([piece])) is not None else "x" for piece in pieces]
    states = iter(sh_contexts("".join(texts)))
    return [[state if state in _QUOTES else "" for state in islice(states, len(text))] for text in texts]


def find_contexts(pieces: Pieces) -> dict[int, Context]:
    """Describe where in the shell code each argument and substitution stands."""
    texts = [constant([piece]) for piece in pieces]
    quotes = find_quotes(pieces)
    contexts = {}
    for index, text in enumerate(texts):
        if text is not None:
            continue
        if _HERE_DOCUMENT.search(constant([piece for piece in pieces[:index] if isinstance(piece, str)]) or ""):
            raise UnsupportedError("it puts values into a here document")
        before = texts[index - 1] if index else " "
        after = texts[index + 1] if index + 1 < len(texts) else " "
        alone = bool(before and after and before[-1] in " \t\n;|&(" and after[0] in " \t\n;|&)")
        contexts[index] = Context(quotes[index][0], alone and not quotes[index][0])
    return contexts


def _place(value: str, context: Context) -> str:
    """Write a value that the shell works out where its text has to go."""
    return f"'\"{value}\"'" if context.quote == "'" else value


class Expressions:
    """Evaluates what stands between {{ and }}, and the values of variables."""

    def __init__(self, assignments: dict[str, dict]):
        self._assignments = assignments

    def evaluate(self, expression: Any, scope: dict[str, Pieces]) -> Pieces:
        if expression is None or isinstance(expression, str):
            return [expression] if expression else []
        kind, *operands = expression
        if kind == "variable":
            return self._variable(operands[0], scope)
        if kind == "join":
            kind, operands = "concatenate", [operands[0], "/", operands[1]]
        if kind in ("concatenate", "format"):
            return [piece for operand in operands for piece in self.evaluate(operand, scope)]
        if kind == "if":
            return self.evaluate(operands[1 if self._condition(operands[0], scope) else 2], scope)
        if kind == "evaluate" and isinstance(operands[0], str):
            return [Substitution(f"$({operands[0].strip()})")]
        if kind == "call":
            return self._call(operands[0], operands[1:], scope)
        raise UnsupportedError(f"it uses an expression that uvtask does not have ({kind})")

    def _variable(self, name: str, scope: dict[str, Pieces]) -> Pieces:
        if name in scope:
            return scope[name]
        if name not in self._assignments:
            raise UnsupportedError(f"it uses the constant {name} of just")
        value = self.evaluate(self._assignments[name]["value"], {})
        text = constant(value)
        if text is not None:
            return [Variable(name, text)]
        return [piece._replace(name=name) if isinstance(piece, Substitution) and piece.code.startswith("$(") and len(value) == 1 else piece for piece in value]

    def _condition(self, condition: Any, scope: dict[str, Pieces]) -> bool:
        operator, *operands = condition
        left, right = (constant(self.evaluate(operand, scope)) for operand in operands)
        if operator not in ("==", "!=") or left is None or right is None:
            raise UnsupportedError("it has a condition that depends on something other than fixed values")
        return (left == right) == (operator == "==")

    def _call(self, function: str, operands: list, scope: dict[str, Pieces]) -> Pieces:
        values = [self.evaluate(operand, scope) for operand in operands]
        texts = [constant(value) for value in values]
        if function == "just_executable":
            return ["just"]
        if function in ("justfile_directory", "justfile_dir"):
            return [Substitution("$PWD")]
        if function == "quote" and len(values) == 1:
            if texts[0] is not None:
                return [quote_for_shell(texts[0])]
            if all(isinstance(piece, Argument) for piece in values[0]) and len(values[0]) == 1:
                return values[0]
        if function in ("env", "env_var", "env_var_or_default") and texts[0] and texts[0].isidentifier():
            if len(texts) == 1:
                return [Substitution(f"${{{texts[0]}?}}")]
            if texts[1] is not None and _PLAIN_DEFAULT.fullmatch(texts[1]):
                return [Substitution(f"${{{texts[0]}-{texts[1]}}}")]
        raise UnsupportedError(f"it uses the function {function}() of just")


class Forwarded(NamedTuple):
    """The parameter that takes the arguments which have no name, and its default."""

    name: str | None = None
    default: str = ""


class Renderer:
    """Writes commands the way uvtask reads them."""

    def __init__(self, shell: tuple[str, ...], fixed_variables: Collection[str]):
        # Empty when it is the one that uvtask uses.
        self._shell = shell
        # Variables that cannot be written as {name}, so their value takes their place.
        self._fixed_variables = fixed_variables
        self.variables: dict[str, str] = {}

    def render(self, step: Step, arguments: Collection[str], forwarded: Forwarded, discard: bool = False) -> str:
        """Return the command. With discard, it ignores the arguments that uvtask adds at the end."""
        interpreter = step.interpreter or self._shell_for(step)
        if not interpreter and (discard or not self._can_append(step, forwarded)):
            interpreter = ("sh", "-c")
        if interpreter:
            command = self._render_program(step, interpreter, forwarded, discard)
            inserted = [piece.name for piece in self._named(step.pieces, forwarded)]
        else:
            command, inserted = self._render_command(step.pieces, arguments, forwarded)
        known = [*arguments, *self.variables]
        found = [name for name in re.findall(r"(?<![{$])\{([A-Za-z_][\w-]*)\}(?!\})", command) if name in known]
        if sorted(found) != sorted(inserted):
            raise UnsupportedError("it has text in braces that uvtask would take for one of its arguments or variables")
        return command.strip()

    def _shell_for(self, step: Step) -> tuple[str, ...]:
        if not self._shell:
            return ()
        text = "".join(piece if isinstance(piece, str) else piece.value if isinstance(piece, Variable) else "x" for piece in step.pieces)
        substitutes = any(isinstance(piece, Substitution) for piece in step.pieces)
        is_plain = _is_posix(self._shell) and not substitutes and not _SHELL_SYNTAX.search(text)
        return () if is_plain else self._shell

    @staticmethod
    def _named(pieces: Pieces, forwarded: Forwarded) -> list[Argument]:
        return [piece for piece in dict.fromkeys(pieces) if isinstance(piece, Argument) and piece.name != forwarded.name]

    @staticmethod
    def _can_append(step: Step, forwarded: Forwarded) -> bool:
        """Whether uvtask, which adds the arguments at the end, puts them where the command wants them."""
        if not step.uses(forwarded.name):
            return True
        pieces = [*step.pieces]
        while pieces and isinstance(pieces[-1], str) and not pieces[-1].strip():
            pieces.pop()
        positions = [index for index, piece in enumerate(pieces) if piece == Argument(forwarded.name or "")]
        return not step.reads_arguments and not forwarded.default and positions == [len(pieces) - 1] and find_contexts(pieces)[positions[0]].alone

    def _render_command(self, pieces: Pieces, arguments: Collection[str], forwarded: Forwarded) -> tuple[str, list[str]]:
        contexts = find_contexts(pieces)
        texts: list[str] = []
        inserted: list[str] = []
        for index, piece in enumerate(pieces):
            if isinstance(piece, str):
                texts.append(piece)
            elif isinstance(piece, Substitution):
                texts.append(self._substitute(piece, contexts[index], pieces))
            elif isinstance(piece, Variable) and (piece.name in self._fixed_variables or piece.name in arguments or self._touches_braces(pieces, index)):
                texts.append(piece.value)
            elif piece.name != forwarded.name:
                if isinstance(piece, Variable):
                    self.variables[piece.name] = piece.value
                elif self._touches_braces(pieces, index):
                    raise UnsupportedError(f"it has braces or a dollar sign right next to {piece.name}")
                texts.append(f"{{{piece.name}}}")
                inserted.append(piece.name)
        return "".join(texts), inserted

    @staticmethod
    def _touches_braces(pieces: Pieces, index: int) -> bool:
        before = constant(pieces[index - 1 : index]) or ""
        after = constant(pieces[index + 1 : index + 2]) or ""
        return before.endswith(("{", "$")) or after.startswith("}")

    @staticmethod
    def _substitute(piece: Substitution, context: Context, pieces: Pieces) -> str:
        if piece.code == "$PWD" and re.search(r"\b(?:cd|pushd)\s", "".join(piece for piece in pieces if isinstance(piece, str))):
            raise UnsupportedError("it uses justfile_directory() after changing the directory")
        return _place(piece.code, context)

    def _render_program(self, step: Step, interpreter: tuple[str, ...], forwarded: Forwarded, discard: bool) -> str:
        """Hand the code over to a program as one quoted word, with the arguments after it."""
        named = self._named(step.pieces, forwarded)
        takes_arguments = step.uses(forwarded.name)
        # The first argument after the code is the name of the program.
        placeholder = [os.path.basename(interpreter[0])] if named or takes_arguments or discard else []
        if _is_posix(interpreter):
            setup = self._set_up(step, named, forwarded.default if takes_arguments else "")
            separator = "\n" if step.interpreter else "; "
            code = "".join(f"{line}{separator}" for line in setup) + self._render_code(step, forwarded)
        elif placeholder or constant(step.pieces) is None:
            raise UnsupportedError(f"it puts arguments or the output of commands into code for {interpreter[0]}")
        else:
            code = constant(step.pieces) or ""
        return " ".join([shlex.join(interpreter), quote_for_shell(code), *placeholder, *(f"{{{argument.name}}}" for argument in named)])

    def _set_up(self, step: Step, named: list[Argument], default: str) -> list[str]:
        """Return the lines that give names to the values that the code uses."""
        lines = [f"{self._shell_name(argument)}=$1; shift" for argument in named]
        lines += [f"{_variable_name(piece)}={piece.code}" for piece in dict.fromkeys(step.pieces) if isinstance(piece, Substitution) and piece.name]
        return [*lines, f"[ $# -gt 0 ] || set -- {default}"] if default else lines

    @staticmethod
    def _shell_name(argument: Argument) -> str:
        return f"arg_{argument.name.replace('-', '_')}"

    def _render_code(self, step: Step, forwarded: Forwarded) -> str:
        pieces = step.pieces
        contexts = find_contexts(pieces)
        texts = []
        for index, piece in enumerate(pieces):
            text = constant([piece])
            if text is not None:
                texts.append(text)
            elif isinstance(piece, Substitution):
                shown = piece._replace(code=f"${{{_variable_name(piece)}}}") if piece.name else piece
                texts.append(self._substitute(shown, contexts[index], pieces))
            elif isinstance(piece, Argument):
                texts.append(self._render_argument(piece, contexts[index], forwarded))
        code = "".join(texts)
        if step.uses(forwarded.name) and _FUNCTION.search(code):
            raise UnsupportedError("it has shell functions, which do not see the arguments of the script")
        return code

    def _render_argument(self, argument: Argument, context: Context, forwarded: Forwarded) -> str:
        is_forwarded = argument.name == forwarded.name
        if is_forwarded and not context.quote:
            if not context.alone:
                raise UnsupportedError(f"it joins {argument.name} to other text")
            return '"$@"'
        value = "$*" if is_forwarded else f"${{{self._shell_name(argument)}}}"
        return _place(value, context) if context.quote else f'"{value}"'


def _variable_name(piece: Substitution) -> str:
    return f"var_{piece.name.replace('-', '_')}"


def _is_posix(interpreter: tuple[str, ...]) -> bool:
    return os.path.basename(interpreter[0]) in POSIX_SHELLS
