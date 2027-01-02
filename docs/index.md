---
title: uvtask, a fast task runner for uv and pyproject.toml scripts
description: uvtask is a fast, zero-dependency task runner for uv. Define project scripts in pyproject.toml and run them with uvx uvtask, in order or in parallel.
---

# uvtask, a task runner for uv

**The scripts section that `pyproject.toml` is missing.** Name your project's commands once, and run them anywhere
that has [uv](https://docs.astral.sh/uv/).

```toml title="pyproject.toml"
[tool.run-script]
lint = "uv run ruff check ."
types = "uv run ty check ."
test = "uv run pytest"
check = { command = ["lint", "types", "test"], parallel = true }
```

```shell
uvx uvtask check
```

![uvtask runs three checks at the same time and labels each line of output](assets/demo.svg)

[Get started](getting-started.md){ .md-button .md-button--primary }
[Compare with the alternatives](comparison.md){ .md-button }

## Why uvtask

- **Nothing to install.** `uvx uvtask` works on a fresh clone, on a colleague's laptop and in CI. It adds no dependency
  to your project and has none of its own.
- **Nothing new to learn.** A script is a name and a shell command. If you have used `npm run` or Composer scripts,
  you already know it.
- **Fast.** Once installed, it adds about 25 ms to your command, less than half of what taskipy, Poe the Poet or Hatch
  add in [our benchmark](comparison.md#benchmark).
- **In order or in parallel.** [Chain scripts](scripts.md#chain-scripts) by name, or
  [run them at the same time](parallel.md) with one key.
- **Named arguments and variables.** `uvtask deploy --env prod` fills in [`{env}`](arguments.md#named-arguments), with
  defaults, choices and safe quoting. [Variables](variables.md) hold what several commands repeat.
- **Hooks.** A script called `pre-test` runs before `test`, and `post-test` [runs after it](hooks.md).
- **The same on every platform.** Set [environment variables and the working directory](environment.md) without shell
  syntax. The tests run on Linux, macOS and Windows.
- **Clear when something goes wrong.** uvtask names the script that failed, suggests the command you meant to type and
  warns about misspelled keys.

## What it does not do

uvtask has no conditions, file watching or typed arguments. When a script needs logic, write a Python file
and call it with `uv run`. If you want those features in the task runner itself,
[the comparison](comparison.md) says which tool has them.

## Next steps

- [Get started](getting-started.md) in two minutes.
- [Write scripts](scripts.md): every format with examples.
- [Migrate](migration.md) from just, Poe the Poet, taskipy, npm, Composer or make.
- [Set up your AI coding agent](ai-agents.md), or give it [llms.txt](https://aiopy.github.io/python-uvtask/llms.txt).
