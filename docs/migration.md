---
title: Migrate to uvtask from Poe the Poet, taskipy, npm, Composer or make
description: How to translate tasks from Poe the Poet, taskipy, npm scripts, Composer scripts and Makefiles to uvtask scripts in pyproject.toml.
---

# Migrate to uvtask

The names are almost all that changes, and from Poe the Poet or taskipy hardly even those. Both tools can live in the
same `pyproject.toml` while you move, because each one reads its own table.

## From Poe the Poet

uvtask understands the keys of Poe the Poet, so most tasks work once you change the name of the table. Before:

```toml
[tool.poe.tasks]
lint = "ruff check ."
test = { cmd = "pytest", help = "Run the tests", env = { APP_ENV = "test" } }
check.parallel = ["lint", "test"]
release = ["check", { cmd = "uv build" }]
```

After:

```toml
[tool.run-script]
lint = "uv run ruff check ."
test = { cmd = "uv run pytest", help = "Run the tests", env = { APP_ENV = "test" } }
check.parallel = ["lint", "test"]
release = ["check", { cmd = "uv build" }]
```

Poe runs tasks inside the virtual environment of the project. In uvtask, write `uv run` yourself.

These keys mean the same in both. Use the ones you prefer, but only one of each row in a script:

| Poe the Poet | uvtask |
|--------------|--------|
| `cmd`, `shell` | `command` |
| `help` | `description` |
| `sequence = [...]` | `command = [...]` |
| `parallel = [...]` | `command = [...]` and `parallel = true` |

As in Poe, the value of `cmd` or `shell` is always a command, even if a script has the same name, and the lines of `cmd`
are joined into one command without the comments.

### What you need to change

| Poe the Poet | In uvtask |
|--------------|-----------|
| `deps = ["build"]` | A [chain](scripts.md#chain-scripts) or a [pre-hook](hooks.md) |
| `script = "pkg.mod:fn"` | `uv run python -c "from pkg.mod import fn; fn()"` or a file |
| `args` | [`args`](arguments.md#named-arguments), with `{name}` in place of `$name`. Only options such as `--name`, and only text. The list form of Poe is an error until you change it |
| `{ ref = "build" }` in a list | `"build"` |
| A list inside another list, or an entry with `env` or other options | A script of its own, called by its name |
| `"test --fast"` in a list, to call a task with arguments | `{ cmd = "uv run pytest --fast" }`, the whole command |
| `$POE_EXTRA_ARGS` | Nothing. Arguments go to the end of every command, also in a list |
| `envfile`, `uses` | No equivalent. `uv run --env-file` loads `.env` files |
| `ignore_fail` outside a parallel script | `"command \|\| true"`. In a [parallel script](parallel.md#when-something-fails) it works as in Poe |

A `script`, `expr`, `switch` or `ref` task is an error until you change it. Other options that uvtask does not know are
ignored with a warning.

### What works differently

- `cmd` runs in the shell. `**` in a path does not search all the subdirectories, and on Windows `cmd.exe` does not
  expand `${NAME}` or `*`.
- `shell` runs in `cmd.exe` on Windows, not in Git Bash.
- `env` values are used as they are, so `"${HOME}/data"` is not expanded.
- A script called `pre-commit` or `pre_commit` is a [hook](hooks.md) if there is another one called `commit`.
- Scripts whose name starts with `_` are listed in the help like the rest.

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
lint = { cmd = "uv run ruff check .", help = "Check the code" }
pre_test = ["lint"]
test = "uv run pytest"
```

- `cmd` and `help` work as they are. They are other names for `command` and `description`.
- `pre_test` and `post_test` are [hooks](hooks.md), as in taskipy.
- `task lint` becomes the name alone in a list: `["lint"]`.
- `task lint && task test` becomes `["lint", "test"]`.
- The post-hook runs only if the script passes, as in taskipy.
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
