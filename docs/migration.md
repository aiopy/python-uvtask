---
title: Migrate to uvtask from just, Poe the Poet, taskipy, npm, Composer or make
description: How to convert a justfile to uvtask scripts with one command, and how to translate tasks from Poe the Poet, taskipy, npm, Composer and make.
---

# Migrate to uvtask

uvtask converts a [justfile](#from-just) for you. From the other tools, the names are almost all that changes. The tasks
of two tools can live in the same `pyproject.toml` while you move, because each one reads its own table.

## From just

uvtask reads the `justfile` and prints the scripts that replace its recipes:

```shell
uvtask --migrate just
```

It changes nothing until you add `--write`, which puts them in `pyproject.toml` and leaves the rest of the file as it is:

```shell
uvtask --migrate just --write
```

It needs `just`, which does the reading. No recipe runs. If `just` is not installed, borrow it with
`uvx --with rust-just uvtask --migrate just`.

This `justfile`:

```just
paths := "src tests"

# Check the code
lint:
    uv run ruff check {{paths}}

# Run the tests
test *args: lint
    uv run pytest {{args}}

deploy target="staging":
    ./deploy.sh {{target}}
```

becomes:

```toml
[tool.uvtask.vars]
paths = "src tests"

[tool.run-script]
lint = { command = "uv run ruff check {paths}", description = "Check the code" }
pre-test = ["lint"]
test = { command = "uv run pytest", description = "Run the tests" }
deploy = { command = "./deploy.sh {target}", args = { target = "staging" } }
```

| just | uvtask |
|------|--------|
| Dependencies, aliases | Entries of a [list](scripts.md#chain-scripts). A [pre-hook](hooks.md), if the recipe takes `*args` that they must not get |
| `target`, `target="x"` | A [named argument](arguments.md#named-arguments): `just deploy prod` becomes `uvtask deploy --target prod` |
| `*args`, `+args`, `args=""` | [Forwarded arguments](arguments.md): `uvtask test -x`. uvtask does not check that `+args` gets one |
| Variables with a fixed value | [Variables](variables.md), or [`env`](environment.md) if they are exported |
| `` `command` ``, `env("NAME")` | `$(command)` and `${NAME}` in the command |
| `[working-directory]`, `[parallel]` | `cwd` and `parallel` |
| `bash`, `sh` or `python` recipes | `bash -c '...'` and so on |
| `@` and `-` before a command | Nothing, because uvtask does not print commands, and <code>&#124;&#124; true</code> |

A recipe that cannot work the same way is left out, and so are the ones that depend on it. uvtask says which ones and
why, so you can write them yourself. These are the usual reasons:

- It asks for confirmation, or runs in the directory where you call it (`[no-cd]`).
- It has a condition that depends on an argument, or uses a function of `just` such as `os()`.
- It is a script for another language. Move it to a file and run that.
- It is in a module.

Check these yourself:

- uvtask does not load `.env` files. Write `uv run --env-file .env`.
- If two dependencies need the same third one, it runs twice. `just` runs it once.
- `just` only shows the recipes for the system where you run it, such as `[macos]`.
- The result has the same shell syntax as the recipes. On Windows uvtask uses `cmd.exe`, where `$(...)`, `sh -c` and
  multiline commands do not work.

## From Poe the Poet

In Poe the Poet:

```toml
[tool.poe.tasks]
test = { cmd = "pytest", help = "Run the tests", env = { APP_ENV = "test" } }
lint = "ruff check ."
check.parallel = ["lint", "test"]
```

In uvtask:

```toml
[tool.run-script]
test = { command = "uv run pytest", description = "Run the tests", env = { APP_ENV = "test" } }
lint = "uv run ruff check ."
check = { command = ["lint", "test"], parallel = true }
```

| Poe the Poet | uvtask |
|--------------|--------|
| `cmd`, `shell` | `command` |
| `help` | `description` |
| `sequence = [...]` | `command = [...]` |
| `parallel = [...]` | `command = [...]` and `parallel = true` |
| `deps = ["build"]` | A [chain](scripts.md#chain-scripts) or a [pre-hook](hooks.md) |
| `script = "pkg.mod:fn"` | `uv run python -c "from pkg.mod import fn; fn()"` or a file |
| `args` | [`args`](arguments.md#named-arguments), with `{name}` in place of `$name`. Only options such as `--name`, and only text |
| `envfile`, `uses` | No equivalent. `uv run --env-file` loads `.env` files |

Poe runs tasks inside the virtual environment of the project. In uvtask, write `uv run` yourself.

When an entry of a parallel task fails, Poe stops the others. uvtask lets them finish.

## From taskipy

In taskipy:

```toml
[tool.taskipy.tasks]
lint = { cmd = "ruff check .", help = "Check the code" }
pre_test = "task lint"
test = "pytest"
```

In uvtask:

```toml
[tool.run-script]
lint = { command = "uv run ruff check .", description = "Check the code" }
pre-test = ["lint"]
test = "uv run pytest"
```

- `cmd` becomes `command`, and `help` becomes `description`.
- `pre_test` and `post_test` become `pre-test` and `post-test`. With an underscore they are not hooks.
- `task lint && task test` becomes `["lint", "test"]`.
- uvtask runs the post-hook even if the script fails. taskipy does not.
- `[tool.taskipy.variables]` becomes [`[tool.uvtask.vars]`](variables.md). Each `{name}` is replaced without `use_vars`.

## From npm or Composer

In npm:

```json
{
  "scripts": {
    "pretest": "npm run lint",
    "lint": "eslint .",
    "test": "vitest run"
  }
}
```

In uvtask:

```toml
[tool.run-script]
pretest = ["lint"]
lint = "uv run ruff check ."
test = "uv run pytest"
```

- `npm run lint` and `@lint` inside a script become the name alone in a list: `["lint"]`.
- Arguments do not need `--`: `npm run test -- --bail` becomes `uvtask test -x`.
- Both hook styles work: `pretest` as in npm, and `pre-test` as in Composer.

## From make

In make:

```make
.PHONY: lint test
lint:
	uv run ruff check .
test: lint
	uv run pytest
```

In uvtask:

```toml
[tool.run-script]
lint = "uv run ruff check ."
test = ["lint", "uv run pytest"]
```

A prerequisite becomes the first entry of the list. uvtask does not look at files, so it runs every command each time. If
your `Makefile` builds files and skips the ones that are up to date, keep it.
