---
title: Set environment variables and the working directory per script
description: Use env and cwd in a uvtask script to set environment variables and the working directory with the same syntax on Linux, macOS and Windows.
---

# Environment and directory

`env` sets environment variables for a script, and `cwd` the directory where it runs:

```toml
[tool.run-script]
test = { command = "uv run pytest", env = { DJANGO_SETTINGS_MODULE = "app.settings.test" }, cwd = "backend" }
```

The syntax is the same on every platform, unlike `NAME=value command`, which does not work on Windows.

## `env`

- Values are strings: write `PORT = "8000"`, not `PORT = 8000`.
- They are used as they are. `"$HOME/data"` is not expanded, and neither are [variables](variables.md).
- They win over a variable that is already set.

uvtask does not load `.env` files, but uv does:

```toml
[tool.run-script]
serve = "uv run --env-file .env fastapi dev app/main.py"
```

## `cwd`

The path is relative to the directory that holds `pyproject.toml`. If it is not a directory, the script fails.

## Chains and hooks

Both options also apply to the [hooks](hooks.md) of the script and to the scripts it references. What those set themselves
wins:

```toml
[tool.run-script]
ci = { command = ["lint", "test"], env = { APP_ENV = "ci", LOG_LEVEL = "error" } }
lint = "uv run ruff check ."
test = { command = "uv run pytest", env = { APP_ENV = "test" } }
```

With `uvtask ci`, `test` gets `APP_ENV=test` and `LOG_LEVEL=error`.
