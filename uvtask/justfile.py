"""Turns the JSON of `just --dump` into uvtask scripts. Only loaded by `uvtask --migrate just`.

A recipe is either converted to something that does the same or left out with a reason. It is
never converted into something that only looks the same.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Collection, Iterable
from typing import Any, NamedTuple

from uvtask.just_commands import (
    PLAIN_WORD,
    POSITIONAL,
    POSIX_SHELLS,
    Argument,
    Expressions,
    Forwarded,
    Pieces,
    Renderer,
    Step,
    Substitution,
    UnsupportedError,
    constant,
    find_contexts,
    find_quotes,
    quote_for_shell,
)
from uvtask.parser import ArgumentParserBuilder

OTHER_SYSTEMS = frozenset(("linux", "macos", "windows", "unix", "android", "dragonfly", "freebsd", "netbsd", "openbsd"))
# Attributes that change nothing here, or that are handled in their own place.
_KNOWN_ATTRIBUTES = frozenset(
    (
        *OTHER_SYSTEMS,
        *("arg", "default", "doc", "env", "exit-message", "extension", "group", "metadata", "no-exit-message", "no-quiet"),
        *("parallel", "positional-arguments", "private", "script", "working-directory"),
    )
)
_PYTHON = re.compile(r"python[\d.]*")
_LIST_RECIPES = re.compile(r"just\s+(?:--list|-l|--choose|--summary)\b.*")
_RUN_RECIPE = re.compile(r"just\s+([A-Za-z_][\w-]*)")
_CALLS_JUST = re.compile(r"(?:^|[;&|(]\s*)just\s")
_CHOICES = re.compile(r"\^?\(?([\w.-]+(?:\|[\w.-]+)*)\)?\$?", re.ASCII)
_COMMENT = re.compile(r"(?:^|\s)#")


class Conversion(NamedTuple):
    scripts: dict[str, dict[str, Any]]
    variables: dict[str, str]
    left_out: dict[str, str]
    notes: list[str]


def _attributes(recipe: dict) -> dict[str, Any]:
    attributes: dict[str, Any] = {}
    for attribute in recipe.get("attributes", []):
        attributes.update({attribute: True} if isinstance(attribute, str) else attribute)
    return attributes


class _Names:
    """Decides what each recipe is called in uvtask, where some names have a meaning."""

    def __init__(self, recipes: Iterable[str], existing: Collection[str]):
        taken = {*recipes, *existing}
        self.renamed: dict[str, str] = {}
        recipes = {*recipes}
        for name in sorted(taken - {*existing}):
            if name == "help" or ArgumentParserBuilder.is_hook(name, dict.fromkeys(taken, "")):
                self.renamed[name] = f"run-{name}"
                while self.renamed[name] in recipes:
                    self.renamed[name] = f"run-{self.renamed[name]}"
        self.taken = {*taken, *self.renamed.values()}

    def __getitem__(self, name: str) -> str:
        return self.renamed.get(name, name)


class JustfileConverter:
    def __init__(self, dump: dict, project_root: str, existing: dict[str, Any] | None = None, existing_variables: dict[str, str] | None = None):
        self._recipes: dict[str, dict] = dump["recipes"]
        self._aliases: dict[str, str] = {name: alias["target"] for name, alias in dump.get("aliases", {}).items()}
        self._modules: list[str] = [*dump.get("modules", {})]
        self._assignments: dict[str, dict] = dump.get("assignments", {})
        self._settings: dict[str, Any] = dump.get("settings", {})
        self._existing = existing or {}
        self._names = _Names([*self._recipes, *self._aliases], self._existing)
        self._expressions = Expressions(self._assignments)
        self._root = project_root
        directory = os.path.dirname(dump.get("source") or "") or project_root
        self._directory = self._relative(os.path.join(directory, self._settings.get("working_directory") or ""))
        self._renderer = Renderer(self._find_shell(), self._find_fixed_variables(existing_variables or {}))
        self._scripts: dict[str, dict[str, Any]] = {}
        self._left_out: dict[str, str] = {}
        self._active: list[str] = []
        self._notes: list[str] = []
        self._hooks: set[str] = set()
        self._unneeded: set[str] = set()
        self._first: str | None = dump.get("first")
        self._env = self._find_env()

    def convert(self) -> Conversion:
        for name in self._recipes:
            self._convert_recipe(name)
        for name, target in self._aliases.items():
            self._convert_alias(name, target)
        self._pin_directories()
        self._add_general_notes()
        order = [self._names[name] for name in (*self._recipes, *self._aliases)]
        names = [name for script in order for name in (f"pre-{script}", script) if name in self._scripts]
        left_out = {name: reason for name, reason in self._left_out.items() if name not in self._unneeded}
        return Conversion({name: self._scripts[name] for name in names}, self._renderer.variables, left_out, self._notes)

    # What applies to the whole file

    def _find_shell(self) -> tuple[str, ...]:
        shell = self._settings.get("shell")
        if not shell:
            return ()
        command = (shell["command"], *shell["arguments"])
        return () if os.path.basename(command[0]) == "sh" and command[1:] in (("-c",), ("-cu",), ("-uc",)) else command

    def _find_fixed_variables(self, existing: dict[str, str]) -> set[str]:
        # Adding a variable also changes the commands that already have its name in braces.
        text = f"{[recipe['body'] for recipe in self._recipes.values()]} {self._existing}"
        return {name for name in self._assignments if f"{{{name}}}" in text or name in existing}

    def _find_env(self) -> dict[str, str]:
        env = {}
        for name, assignment in self._assignments.items():
            if not assignment.get("export") and not self._settings.get("export"):
                continue
            try:
                value = constant(self._expressions.evaluate(assignment["value"], {}))
            except UnsupportedError:
                value = None
            if value is not None:
                env[name] = value
            elif assignment.get("export"):
                self._notes.append(f"the environment variable {name} is not set, because its value is not fixed")
        return env

    def _relative(self, path: str) -> str:
        try:
            return os.path.relpath(path, self._root).replace(os.sep, "/")
        except ValueError:  # Another drive, on Windows.
            return path

    def _pin_directories(self) -> None:
        """Keep the directory of a script from reaching the ones it runs."""
        pending = [script for script in self._scripts.values() if script.get("cwd", ".") != self._directory]
        pinned = []
        while pending:
            command = pending.pop()["command"]
            for name in command if isinstance(command, list) else [command]:
                if name in self._scripts and name not in pinned:
                    pinned.append(name)
                    pending.append(self._scripts[name])
        for name in pinned:
            self._scripts[name].setdefault("cwd", self._directory)

    def _add_general_notes(self) -> None:
        if any(self._settings.get(key) for key in ("dotenv_load", "dotenv_filename", "dotenv_path", "dotenv_required", "dotenv_command")):
            self._notes.append("uvtask does not load .env files; `uv run --env-file .env` does")
        for module in self._modules:
            self._notes.append(f"the recipes of the module '{module}' are left out")
        for name, renamed in self._names.renamed.items():
            if renamed in self._scripts:
                reason = "is reserved" if name == "help" else "would run as a hook"
                self._notes.append(f"'{name}' is now '{renamed}', because '{name}' {reason} in uvtask")
        if self._first and self._names[self._first] in self._scripts:
            self._notes.append(f"`just` on its own runs '{self._first}', and `uvtask` on its own lists the scripts")
        if named := [name for name, script in self._scripts.items() if script.get("args") and name not in self._hooks]:
            example = f"uvtask {named[0]} --{next(iter(self._scripts[named[0]]['args']))} VALUE"
            self._notes.append(f"arguments go by name, as in `{example}`: {', '.join(named)}")

    # One recipe

    def _convert_recipe(self, name: str) -> None:
        if name in self._scripts or self._names[name] in self._scripts or name in self._left_out:
            return
        if self._names[name] in self._existing:
            self._note_once(f"'{self._names[name]}' is already in pyproject.toml, which stays as it is")
            return
        self._active.append(name)
        try:
            self._scripts.update(self._build_scripts(name, self._recipes[name]))
        except UnsupportedError as error:
            self._left_out[name] = str(error)
        finally:
            self._active.pop()

    def _convert_alias(self, name: str, target: str) -> None:
        if self._names[name] in self._existing:
            self._note_once(f"'{self._names[name]}' is already in pyproject.toml, which stays as it is")
            return
        if target in self._left_out or target not in self._recipes:
            self._left_out[name] = f"it is an alias of '{target}', which is left out"
            return
        script: dict[str, Any] = {"command": [self._names[target]]}
        # An argument only reaches a script through others that know it.
        if args := self._scripts.get(self._names[target], {}).get("args"):
            script["args"] = args
        self._scripts[self._names[name]] = script

    def _check_attributes(self, attributes: dict[str, Any]) -> None:
        if self._settings.get("no_cd") or "no-cd" in attributes:
            raise UnsupportedError("it runs in the directory where you call it, and uvtask always starts in the one of pyproject.toml")
        if "confirm" in attributes:
            raise UnsupportedError("it asks for confirmation")
        for attribute in attributes:
            if attribute not in _KNOWN_ATTRIBUTES:
                raise UnsupportedError(f"it has the attribute [{attribute}]")

    def _build_scripts(self, name: str, recipe: dict) -> dict[str, dict[str, Any]]:
        attributes = _attributes(recipe)
        self._check_attributes(attributes)
        args: dict[str, dict[str, Any]] = {}
        forwarded = Forwarded()
        scope: dict[str, Pieces] = {}
        for parameter in recipe["parameters"]:
            argument = self._build_argument(parameter)
            scope[parameter["name"]] = [Argument(argument)]
            if parameter["kind"] != "singular":
                forwarded = Forwarded(argument, self._default(parameter) or "")
            else:
                args[argument] = self._describe_argument(name, parameter)
        steps = self._build_steps(recipe, scope, args)
        if not steps:
            self._unneeded.add(name)
            reason = "`uvtask` on its own lists the scripts" if recipe["body"] else "it does nothing"
            self._notes.append(f"'{name}' is not needed, because {reason}")
            raise UnsupportedError(reason)
        forwarded = self._find_forwarded(args, steps, forwarded)
        scripts = self._render_steps(self._names[name], steps, args, forwarded)
        script = scripts[self._names[name]]
        if recipe.get("doc"):
            scripts[self._names[name]] = {"command": script.pop("command"), "description": recipe["doc"], **script}
        self._set_options(scripts[self._names[name]], name, recipe, steps, attributes)
        self._check_repeated(name)
        if late := [piece.name for step in steps[1:] for piece in step.pieces if isinstance(piece, Substitution) and piece.name]:
            self._notes.append(f"'{self._names[name]}' works out {', '.join(dict.fromkeys(late))} when it is used; just does it before the recipe starts")
        return scripts

    def _set_options(self, script: dict[str, Any], name: str, recipe: dict, steps: list[Step], attributes: dict[str, Any]) -> None:
        env = {**self._env}
        if "env" in attributes:
            key, value = (constant(self._expressions.evaluate(part, {})) for part in attributes["env"])
            if key is None or value is None:
                raise UnsupportedError("it sets an environment variable to a value that is not fixed")
            env[key] = value
        directory = self._directory
        if "working-directory" in attributes:
            path = constant(self._expressions.evaluate(attributes["working-directory"], {}))
            if path is None:
                raise UnsupportedError("its working directory is not fixed")
            directory = self._relative(os.path.join(self._root, self._directory, path))
        if any(step.reference is None for step in steps):
            script.update({"env": env} if env else {})
            script.update({"cwd": directory} if directory != "." else {})
        if "parallel" in attributes and len(recipe["dependencies"]) > 1:
            if all(step.reference for step in steps) and recipe["priors"] in (0, len(steps)):
                script["parallel"] = True
            else:
                self._notes.append(f"'{self._names[name]}' runs its dependencies one after another instead of in parallel")
        if systems := sorted(OTHER_SYSTEMS & attributes.keys()):
            self._notes.append(f"'{self._names[name]}' is only for {', '.join(systems)} in the justfile, and uvtask runs it everywhere")

    def _check_repeated(self, name: str) -> None:
        def visit(recipe: str) -> Iterable[str]:
            for dependency in self._recipes[recipe]["dependencies"]:
                if dependency["recipe"] in self._recipes and not dependency["arguments"]:
                    yield dependency["recipe"]
                    yield from visit(dependency["recipe"])

        visited = [*visit(name)]
        if repeated := [f"'{other}'" for other in dict.fromkeys(visited) if visited.count(other) > 1]:
            self._notes.append(f"'{self._names[name]}' runs {', '.join(repeated)} more than once; just runs each dependency once")

    # Parameters

    @staticmethod
    def _build_argument(parameter: dict) -> str:
        if parameter.get("value") or parameter.get("flag") or parameter.get("multiple") or parameter.get("min") or parameter.get("max"):
            raise UnsupportedError(f"its parameter {parameter['name']} is a flag or takes several values")
        name = parameter.get("long") or parameter["name"]
        if not re.fullmatch(r"[A-Za-z_][\w-]*", name, re.ASCII):
            raise UnsupportedError(f"{name} is not a valid name for an argument")
        return name

    def _default(self, parameter: dict) -> str | None:
        if parameter.get("default") is None:
            return None
        value = constant(self._expressions.evaluate(parameter["default"], {}))
        if value is None:
            raise UnsupportedError(f"the default of {parameter['name']} is not a fixed value")
        return value

    def _describe_argument(self, recipe: str, parameter: dict) -> dict[str, Any]:
        argument: dict[str, Any] = {}
        if parameter.get("help"):
            argument["description"] = parameter["help"]
        default = self._default(parameter)
        if default is not None:
            argument["default"] = default
        pattern = parameter.get("pattern")
        if pattern:
            choices = _CHOICES.fullmatch(pattern if isinstance(pattern, str) else "|".join(pattern))
            if choices and (default is None or default in choices[1].split("|")):
                argument["choices"] = choices[1].split("|")
            else:
                self._notes.append(f"'{self._names[recipe]}' does not check the pattern of {parameter['name']}")
        return argument

    @staticmethod
    def _find_forwarded(args: dict[str, dict[str, Any]], steps: list[Step], forwarded: Forwarded) -> Forwarded:
        """Look for parameters that stand for any number of words, such as `args=""`.

        uvtask passes the value of an argument as one word, so these take the forwarded arguments.
        """
        for name in [*args]:
            default = args[name].get("default")
            if default is None or PLAIN_WORD.fullmatch(default):
                continue
            contexts = [find_contexts(step.pieces)[index] for step in steps for index, piece in enumerate(step.pieces) if piece == Argument(name)]
            if all(context.quote or (not default and not context.alone) for context in contexts):
                continue
            if forwarded.name is not None or not all(context.alone for context in contexts):
                raise UnsupportedError(f"the value of {name} can be several words, and uvtask would pass it as one")
            forwarded = Forwarded(name, default)
            del args[name]
        return forwarded

    # Dependencies and commands

    def _build_steps(self, recipe: dict, scope: dict[str, Pieces], args: Collection[str]) -> list[Step]:
        dependencies = [self._build_dependency(dependency, scope, args) for dependency in recipe["dependencies"]]
        before, after = dependencies[: recipe["priors"]], dependencies[recipe["priors"] :]
        attributes = _attributes(recipe)
        if recipe.get("shebang"):
            body = [self._build_program(recipe, attributes, scope)]
        else:
            body = self._build_body(recipe, attributes, scope, args)
        exports = self._build_exports(recipe, scope)
        body = [step if step.reference else step._replace(pieces=[*exports, *step.pieces]) for step in body]
        return [step for steps in (*before, body, *after) for step in steps]

    def _build_exports(self, recipe: dict, scope: dict[str, Pieces]) -> Pieces:
        pieces: Pieces = []
        for parameter in recipe["parameters"]:
            if not parameter.get("export") and not self._settings.get("export"):
                continue
            name, value = parameter["name"], scope[parameter["name"]]
            text = constant(value)
            if text is not None:
                pieces += [f"export {name}={quote_for_shell(text)}; "]
            elif parameter["kind"] == "singular":
                pieces += [f'export {name}="', *value, '"; ']
            elif parameter.get("export"):
                raise UnsupportedError(f"it exports {name}, which takes several values")
        return pieces

    def _build_dependency(self, dependency: dict, scope: dict[str, Pieces], args: Collection[str]) -> list[Step]:
        name = dependency["recipe"]
        if name not in self._recipes:
            raise UnsupportedError(f"it depends on '{name}', which is in a module")
        if dependency.get("star"):
            raise UnsupportedError(f"it runs '{name}' once for each argument")
        return self._run_recipe(name, [self._expressions.evaluate(argument, scope) for argument in dependency["arguments"]], args)

    def _run_recipe(self, name: str, values: list[Pieces], args: Collection[str]) -> list[Step]:
        """Refer to a recipe, or write its commands out if it does not run with its defaults."""
        self._convert_recipe(name)
        if name in self._left_out:
            raise UnsupportedError(f"it runs '{name}', which is left out")
        # An argument also reaches the scripts that have another one with the same name.
        if not values and not {*args} & self._reachable_arguments(self._names[name]):
            return [Step([], self._names[name])]
        recipe = self._recipes[name]
        if self._names[name] in self._existing:
            raise UnsupportedError(f"it passes arguments to '{name}', which is already in pyproject.toml")
        if {"working-directory", "env"} & _attributes(recipe).keys():
            raise UnsupportedError(f"it passes arguments to '{name}', which has its own environment")
        scope: dict[str, Pieces] = {}
        for position, parameter in enumerate(recipe["parameters"]):
            given = values[position:] if parameter["kind"] != "singular" else values[position : position + 1]
            if given:
                scope[parameter["name"]] = [piece for value in given for piece in (" ", *value)][1:]
            else:
                scope[parameter["name"]] = [self._default(parameter) or ""]
        return self._build_steps(recipe, scope, args)

    def _reachable_arguments(self, name: str) -> set[str]:
        script = self._scripts.get(name)
        if script is None:
            return set()
        commands = script["command"] if isinstance(script["command"], list) else []
        return {*script.get("args", ())}.union(*map(self._reachable_arguments, [f"pre-{name}", *commands]))

    def _build_program(self, recipe: dict, attributes: dict[str, Any], scope: dict[str, Pieces]) -> Step:
        lines = [self._evaluate_line(line, scope) for line in recipe["body"]]
        words = self._find_interpreter(attributes, lines)
        program = os.path.basename(words[0]) if words else ""
        if program not in POSIX_SHELLS and not _PYTHON.fullmatch(program):
            raise UnsupportedError(f"it is a script for '{' '.join(words)}'; move it to a file and run that")
        code: Pieces = [piece for line in lines for piece in (*line, "\n")][:-1]
        text = constant([piece for piece in code if isinstance(piece, str)]) or ""
        if re.search(r"\$\{?(?:0|BASH_SOURCE)\b|\b__file__\b", text):
            raise UnsupportedError("it is a script that looks for its own file")
        reads = self._is_positional(attributes) and bool(POSITIONAL.search(text))
        if reads and [parameter["kind"] for parameter in recipe["parameters"]] not in (["star"], ["plus"]):
            raise UnsupportedError("it is a script that reads its parameters by position")
        return Step(code, interpreter=(program, *words[1:], "-c"), reads_arguments=reads)

    def _find_interpreter(self, attributes: dict[str, Any], lines: list[Pieces]) -> list[str]:
        """Return the command that runs a script, and take its first line out if it is there."""
        if "script" in attributes:
            script = attributes["script"] or self._settings.get("script_interpreter") or {"command": "sh", "arguments": ["-eu"]}
            return [str(constant(self._expressions.evaluate(word, {}))) for word in (script["command"], *script["arguments"])]
        words = (constant(lines.pop(0)) or "").removeprefix("#!").split()
        if words and os.path.basename(words[0]) == "env":
            words.pop(0)
        return words[1:] if words and words[0] == "-S" else words

    def _is_positional(self, attributes: dict[str, Any]) -> bool:
        return bool(self._settings.get("positional_arguments")) or "positional-arguments" in attributes

    def _evaluate_line(self, line: list, scope: dict[str, Pieces]) -> Pieces:
        pieces: Pieces = []
        for fragment in line:
            if isinstance(fragment, str):
                pieces.append(fragment.replace("{{{{", "{{"))
            else:
                pieces += self._expressions.evaluate(fragment[0], scope)
        return pieces

    def _build_body(self, recipe: dict, attributes: dict[str, Any], scope: dict[str, Pieces], args: Collection[str]) -> list[Step]:
        steps: list[Step] = []
        for line in self._join_lines(recipe["body"]):
            pieces, ignores_errors = self._strip_sigils(self._evaluate_line(line, scope))
            text = (constant(pieces) or "").strip()
            if _LIST_RECIPES.fullmatch(text) or (not text and constant(pieces) is not None):
                continue
            called = _RUN_RECIPE.fullmatch(text)
            name = self._aliases.get(called[1], called[1]) if called else ""
            if name in self._recipes and name not in self._active and not ignores_errors:
                steps += self._run_recipe(name, [], args)
                continue
            if _CALLS_JUST.search(constant([piece for piece in pieces if isinstance(piece, str)]) or ""):
                self._note_once(f"'{self._names[recipe['name']]}' still calls just")
            if self._is_positional(attributes):
                pieces, reads = self._name_positional(pieces, recipe["parameters"], scope)
            else:
                reads = False
            if ignores_errors:
                if _COMMENT.search(text) or text.endswith(("&", ";")):
                    raise UnsupportedError("it ignores the errors of a command that does not end at the end of the line")
                pieces = [*pieces, " || true"]
            steps.append(Step(pieces, reads_arguments=reads))
        return steps

    def _note_once(self, note: str) -> None:
        if note not in self._notes:
            self._notes.append(note)

    @staticmethod
    def _join_lines(body: list[list]) -> Iterable[list]:
        """Put the lines that end with a backslash together with the next one, as just does."""
        joined: list = []
        for line in body:
            fragments = [*line]
            if joined and fragments and isinstance(fragments[0], str):
                fragments[0] = fragments[0].lstrip()
            elif not joined and fragments and isinstance(fragments[0], str) and fragments[0].startswith("#"):
                continue
            joined += fragments
            if joined and isinstance(joined[-1], str) and joined[-1].endswith("\\"):
                joined[-1] = joined[-1][:-1]
                continue
            if joined:
                yield joined
            joined = []
        if joined:
            yield joined

    def _strip_sigils(self, pieces: Pieces) -> tuple[Pieces, bool]:
        """Drop the @ that hides a command, which uvtask never prints, and the - that ignores its errors."""
        if not pieces or not isinstance(pieces[0], str):
            return pieces, False
        text = pieces[0].lstrip("@-")
        sigils = pieces[0][: len(pieces[0]) - len(text)]
        if self._settings.get("guards") and text.startswith("?"):
            raise UnsupportedError("it stops without an error if a command fails")
        return [text, *pieces[1:]], "-" in sigils

    @staticmethod
    def _name_positional(pieces: Pieces, parameters: list[dict], scope: dict[str, Pieces]) -> tuple[Pieces, bool]:
        """Replace $1 and "$@" with the parameters they stand for."""
        variadic = [parameter["kind"] for parameter in parameters] in (["star"], ["plus"])
        named: Pieces = []
        reads = False
        for piece, states in zip(pieces, find_quotes(pieces), strict=True):
            if not isinstance(piece, str):
                named.append(piece)
                continue
            start = 0
            for match in re.finditer(r'"\$@"|' + POSITIONAL.pattern, piece):
                if states[match.start()] == "'" or piece[: match.start()].endswith("\\"):
                    continue
                position = int(match[1] or 0)
                if variadic and match[0] in ('"$@"', "$@") and not states[match.start()]:
                    value = scope[parameters[0]["name"]]
                elif variadic:
                    reads = True
                    continue
                elif 0 < position <= len(parameters) and parameters[position - 1]["kind"] == "singular":
                    value = scope[parameters[position - 1]["name"]]
                else:
                    raise UnsupportedError("it reads its parameters by position")
                named += [piece[start : match.start()], *value]
                start = match.end()
            named.append(piece[start:])
        return [piece for piece in named if piece != ""], reads

    # Writing the script

    def _render_steps(self, name: str, steps: list[Step], args: dict[str, dict[str, Any]], forwarded: Forwarded) -> dict[str, dict[str, Any]]:
        """Return the script, and a pre-hook for what must not get the forwarded arguments."""
        users = [index for index, step in enumerate(steps) if step.uses(forwarded.name)] if forwarded.name else []
        split = users[0] if users else 0
        hook = f"pre-{name}"
        if split and hook in self._names.taken:
            raise UnsupportedError(f"only some of its commands get {forwarded.name}, and the name '{hook}' is taken")
        scripts = {}
        if split:
            used = {argument: value for argument, value in args.items() if any(step.uses(argument) for step in steps[:split])}
            scripts[hook] = self._render_script(hook, steps[:split], used, forwarded, lambda index: False)
            self._hooks.add(hook)
        scripts[name] = self._render_script(name, steps[split:], args, forwarded, lambda index: bool(users) and index + split not in users)
        return scripts

    def _render_script(
        self, name: str, steps: list[Step], args: dict[str, dict[str, Any]], forwarded: Forwarded, discards: Callable[[int], bool]
    ) -> dict[str, Any]:
        commands = []
        for index, step in enumerate(steps):
            if step.reference is not None:
                if discards(index):
                    raise UnsupportedError(f"it runs '{step.reference}' after a command that gets {forwarded.name}, and uvtask would pass them to both")
                commands.append(step.reference)
                continue
            command = self._renderer.render(step, args, forwarded, discards(index))
            # The space tells the program from the script of the same name.
            commands.append(f"{command} " if command in self._names.taken and (len(steps) > 1 or command != name) else command)
        script: dict[str, Any] = {"command": commands[0] if len(steps) == 1 and steps[0].reference is None else commands}
        if args:
            script["args"] = {argument: value["default"] if value.keys() == {"default"} else value for argument, value in args.items()}
        return script
