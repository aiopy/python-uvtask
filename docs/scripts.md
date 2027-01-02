---
title: Write scripts in pyproject.toml
description: "Every way to define a uvtask script in pyproject.toml: strings, lists, tables with a description, chains, groups and multiline commands."
---

# Write scripts

Scripts live in the `[tool.run-script]` table of `pyproject.toml`. The key is the name, and the value is what it runs.

## Formats

=== "String"

    One shell command.

    ```toml
    [tool.run-script]
    format = "uv run ruff format ."
    ```

=== "List"

    Several commands or scripts, in order.

    ```toml
    [tool.run-script]
    lint = "uv run ruff check ."
    check = ["lint", "uv run pytest"]
    ```

=== "Table"

    A string or a list in `command`, plus [options](configuration.md).

    ```toml
    [tool.run-script]
    lint = { command = "uv run ruff check .", description = "Check code quality" }
    ```

The `description` appears in `uvtask --help`, in `uvtask help <script>` and in [tab completion](completion.md).

A long table is easier to read with its own header:

```toml
[tool.run-script.serve]
command = "uv run fastapi dev app/main.py"
description = "Start the development server"
env = { APP_ENV = "local" }
```

## Chain scripts

When an entry of a list is the name of another script, that script runs. Any other entry is a shell command.

```toml
[tool.run-script]
lint = "uv run ruff check ."
test = "uv run pytest"
static = ["lint", "uv run ty check ."]
all = ["static", "test"]
```

`uvtask all` runs `lint`, `ty` and `test`. Each script runs with its own [hooks](hooks.md),
[environment and directory](environment.md).

If a command fails, the rest do not run and uvtask exits with its code. It also names the script that failed:

```text
error: 'lint' failed with exit code 1: uv run ruff check .
```

On Linux and macOS the last command takes over the uvtask process, so if that one fails you see only its own output.

To run the entries at the same time, see [Run scripts in parallel](parallel.md).

A script can have the name of the program it runs. `pytest = "pytest"` runs the program, not itself. Two scripts that
call each other are an error.

## Group scripts

A colon in the name keeps related scripts together. It has no special meaning, and TOML needs quotes around it:

```toml
[tool.run-script]
db = ["db:migrate", "db:seed"]
"db:migrate" = "uv run alembic upgrade head"
"db:seed" = "uv run python -m app.seed"
```

## Multiline commands

On Linux and macOS, a multiline string runs as one shell script:

```toml
[tool.run-script]
release = """
set -e
uv build
uv publish
"""
```

!!! warning "Start with `set -e`"

    Without it the shell goes on after a line that fails, and only the last line decides if the script failed.

On Windows, `cmd.exe` would run only the first line, so uvtask stops with an error. A list works on every platform and
stops at the first failure, so prefer it when you do not need shell variables or loops.

## Shell syntax

Commands run in `/bin/sh` on Linux and macOS and in `cmd.exe` on Windows, so pipes, `&&` and redirections work as they
do there. For a script that must work on every platform, keep each command simple, and use
[`env` and `cwd`](environment.md) instead of `export` and `cd`.

## Where scripts run

uvtask uses the closest `pyproject.toml`, starting in the current directory and going up. Scripts run from the directory
that holds it, wherever you call them from.
