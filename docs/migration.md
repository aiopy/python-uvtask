---
title: Migrate to uvtask from Poe the Poet, taskipy, npm, Composer or make
description: How to translate tasks from Poe the Poet, taskipy, npm scripts, Composer scripts and Makefiles to uvtask scripts in pyproject.toml.
---

# Migrate to uvtask

The names are almost all that changes. Both tools can live in the same `pyproject.toml` while you move, because each one
reads its own table.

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
