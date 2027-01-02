from typing import Any

import pytest

from uvtask.justfile import Conversion, JustfileConverter

VERSION = ["variable", "version"]
TARGET = ["variable", "target"]
BASH = {"shell": {"command": "bash", "arguments": ["-c"]}}


def recipe(*body: str | list, **options: Any) -> dict:
    dependencies = [{"recipe": dependency, "arguments": []} if isinstance(dependency, str) else dependency for dependency in options.pop("dependencies", [])]
    lines = [[line] if isinstance(line, str) else line for line in body]
    return {"body": lines, "dependencies": dependencies, "priors": len(dependencies), "parameters": [], "attributes": [], **options}


def parameter(name: str, kind: str = "singular", **options: Any) -> dict:
    return {"name": name, "kind": kind, "default": None, **options}


def convert(recipes: dict[str, dict], existing: dict | None = None, existing_variables: dict | None = None, **dump: Any) -> Conversion:
    named = {name: {"name": name, **value} for name, value in recipes.items()}
    return JustfileConverter({"recipes": named, **dump}, "/project", existing, existing_variables).convert()


def assignment(value: Any, **options: Any) -> dict:
    return {"value": value, **options}


class TestScripts:
    def test_description_and_order(self) -> None:
        scripts = convert({"b": recipe("one", doc="Does b"), "a": recipe("two", dependencies=["b"])}).scripts
        assert list(scripts.items()) == [("b", {"command": "one", "description": "Does b"}), ("a", {"command": ["b", "two"]})]

    def test_commands_with_the_name_of_a_recipe_stay_commands(self) -> None:
        scripts = convert({"pytest": recipe("pytest"), "ruff": recipe("echo", "ruff"), "all": recipe("pytest")}).scripts
        assert [script["command"] for script in scripts.values()] == ["pytest", ["echo", "ruff "], "pytest "]

    def test_forwarded_arguments_do_not_reach_the_rest(self) -> None:
        recipes = {
            "lint": recipe("ruff"),
            "test": recipe([["variable", "args"]], parameters=[parameter("args", "star")], dependencies=["lint"]),
        }
        recipes["test"]["body"] = [["pytest ", [["variable", "args"]]]]
        assert convert(recipes).scripts == {"lint": {"command": "ruff"}, "pre-test": {"command": ["lint"]}, "test": {"command": "pytest"}}

    def test_directories(self) -> None:
        attributes = [{"working-directory": "web"}]
        scripts = convert(
            {"build": recipe("make"), "web": recipe("npm", dependencies=["build"], attributes=attributes)}, source="/project/tools/justfile"
        ).scripts
        assert scripts == {"build": {"command": "make", "cwd": "tools"}, "web": {"command": ["build", "npm"], "cwd": "tools/web"}}

    def test_parallel(self) -> None:
        recipes = {"a": recipe("a1"), "b": recipe("b1"), "both": recipe(dependencies=["a", "b"], attributes=["parallel"])}
        assert convert(recipes).scripts["both"] == {"command": ["a", "b"], "parallel": True}
        recipes["both"] = recipe("echo", dependencies=["a", "b"], attributes=["parallel"])
        conversion = convert(recipes)
        assert conversion.scripts["both"] == {"command": ["a", "b", "echo"]}
        assert "'both' runs its dependencies one after another instead of in parallel" in conversion.notes

    def test_another_shell_runs_what_has_shell_syntax(self) -> None:
        scripts = convert({"a": recipe("uv sync", "[[ -d a ]]")}, settings=BASH).scripts
        assert scripts["a"]["command"] == ["uv sync", "bash -c '[[ -d a ]]'"]

    def test_named_options(self) -> None:
        parameters = [parameter("target", long="to", help="Where", pattern=["prod|dev"], default="dev")]
        conversion = convert({"deploy": recipe(["echo ", [TARGET]], parameters=parameters)})
        assert conversion.scripts["deploy"] == {
            "command": "echo {to}",
            "args": {"to": {"description": "Where", "default": "dev", "choices": ["prod", "dev"]}},
        }

    def test_aliases_take_the_same_arguments(self) -> None:
        conversion = convert({"test": recipe(["echo ", [TARGET]], parameters=[parameter("target")])}, aliases={"t": {"target": "test"}})
        assert conversion.scripts["t"] == {"command": ["test"], "args": {"target": {}}}


class TestVariables:
    @pytest.mark.parametrize(
        ("line", "existing", "existing_variables", "command", "variables"),
        [
            (["v", [VERSION]], {}, {}, "v{version}", {"version": "1"}),
            (["${", [VERSION], "}"], {}, {}, "${1}", {}),
            (["{", [VERSION]], {}, {}, "{1", {}),
            (["{version} ", [VERSION]], {}, {}, "{version} 1", {}),
            (["v", [VERSION]], {"old": "awk {version}"}, {}, "v1", {}),
            (["v", [VERSION]], {}, {"version": "2"}, "v1", {}),
        ],
    )
    def test_are_used_where_they_are_safe(self, line: list, existing: dict, existing_variables: dict, command: str, variables: dict) -> None:
        conversion = convert({"a": recipe(line)}, existing, existing_variables, assignments={"version": assignment("1")})
        assert (conversion.scripts["a"]["command"], conversion.variables) == (command, variables)

    def test_exported_ones_go_to_the_environment(self) -> None:
        assignments = {"A": assignment("1", export=True), "B": assignment(["evaluate", "date"], export=True)}
        conversion = convert({"a": recipe("echo"), "b": recipe(dependencies=["a"])}, assignments=assignments)
        assert conversion.scripts == {"a": {"command": "echo", "env": {"A": "1"}}, "b": {"command": ["a"]}}
        assert conversion.notes == ["the environment variable B is not set, because its value is not fixed"]


class TestNames:
    def test_what_is_in_pyproject_stays(self) -> None:
        conversion = convert({"lint": recipe("ruff"), "all": recipe(dependencies=["lint"])}, {"lint": "flake8"})
        assert conversion.scripts == {"all": {"command": ["lint"]}}
        assert conversion.notes == ["'lint' is already in pyproject.toml, which stays as it is"]

    def test_hooks_of_existing_scripts(self) -> None:
        assert list(convert({"pretest": recipe("echo"), "run-pretest": recipe("echo")}, {"test": "pytest"}).scripts) == ["run-run-pretest", "run-pretest"]


class TestLeftOut:
    @pytest.mark.parametrize(
        ("options", "reason"),
        [
            (recipe("rm", attributes=[{"confirm": None}]), "asks for confirmation"),
            (recipe("rm", attributes=["no-cd"]), "the directory where you call it"),
            (recipe("rm", attributes=["future"]), "[future]"),
            (recipe([[["call", "os"]]]), "os()"),
            (recipe([[["variable", "BOLD"]]]), "constant BOLD"),
            (recipe([[["assert", ["==", "a", "b"], "no"]]]), "(assert)"),
            (recipe("#!/usr/bin/env node", "1", shebang=True), "'node'"),
            (recipe("#!/bin/sh", 'cd "$(dirname "$0")"', shebang=True), "its own file"),
            (recipe("#!/bin/sh", "cat <<END", [[TARGET]], "END", shebang=True, parameters=[parameter("target")]), "here document"),
            (recipe("#!/usr/bin/env python3", ["print('", [TARGET], "')"], shebang=True, parameters=[parameter("target")]), "code for python3"),
            (recipe(["a {target} ", [TARGET]], parameters=[parameter("target")]), "text in braces"),
            (recipe(["a $", [TARGET]], parameters=[parameter("target")]), "right next to target"),
            (recipe("a", parameters=[parameter("target", value="yes")]), "flag"),
            (recipe("a", parameters=[parameter("target", default=["evaluate", "date"])]), "default of target"),
            (recipe(["a ", [TARGET]], "b", parameters=[parameter("target", "star")], dependencies=["pre-x"]), "'pre-x'"),
            (recipe(["a --b=", [TARGET]], parameters=[parameter("target", default="c d")]), "several words"),
            (recipe("-a # b"), "ignores the errors"),
            (recipe("a", dependencies=["module::b"]), "module"),
            (recipe("a", dependencies=[{"recipe": "other", "arguments": [], "star": 0}]), "depends on 'other'"),
        ],
    )
    def test_reasons(self, options: dict, reason: str) -> None:
        conversion = convert({"x": options})
        assert not conversion.scripts
        assert reason in conversion.left_out["x"]

    def test_reaches_what_needs_it(self) -> None:
        recipes = {"a": recipe("rm", attributes=["no-cd"]), "b": recipe(dependencies=["a"]), "c": recipe("just b"), "d": recipe("echo")}
        conversion = convert(recipes, aliases={"e": {"target": "c"}})
        assert list(conversion.scripts) == ["d"]
        assert list(conversion.left_out) == ["a", "b", "c", "e"]

    def test_notes_about_the_whole_file(self) -> None:
        conversion = convert({"a": recipe("echo", attributes=["linux"])}, modules={"sub": {}}, settings={"dotenv_load": True}, first="a")
        assert conversion.notes == [
            "'a' is only for linux in the justfile, and uvtask runs it everywhere",
            "uvtask does not load .env files; `uv run --env-file .env` does",
            "the recipes of the module 'sub' are left out",
            "`just` on its own runs 'a', and `uvtask` on its own lists the scripts",
        ]
