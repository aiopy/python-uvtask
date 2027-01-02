---
title: Get started with uvtask
description: Add scripts to pyproject.toml and run them with uvx uvtask. Install uvtask with uv tool install for daily use.
---

# Get started

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) and a project with a `pyproject.toml`. uvtask
runs on Python 3.11 or later, which uv downloads if you do not have it. Your project can use any version.

## 1. Add scripts

```toml title="pyproject.toml"
[tool.run-script]
lint = "uv run ruff check ."
test = { command = "uv run pytest", description = "Run the tests" }
check = ["lint", "test"]
```

!!! tip "Use `uv run` for the tools of your project"

    uvtask runs commands in your shell and does not activate the virtual environment. `uv run pytest` always finds the
    `pytest` of the project. Plain `pytest` only works if it is on your `PATH`.

## 2. Run one

```shell
uvx uvtask check
```

`lint` runs first and then `test`. If `lint` fails, `test` does not run.

Anything after the name goes to the command:

```shell
uvx uvtask test -k login -x   # runs: uv run pytest -k login -x
```

## 3. See what a project offers

```shell
uvx uvtask              # list the scripts and their descriptions
uvx uvtask help check   # show what a script runs
```

It works from any directory of the project, because uvtask looks for the closest `pyproject.toml` going up.

## Install it

`uvx` is all you need. For daily use, installing it is shorter to type, starts faster and allows
[tab completion](completion.md):

```shell
uv tool install uvtask
uvtask check
```

To update it:

```shell
uv tool upgrade uvtask   # if you installed it
uvx uvtask@latest        # if you use uvx, which keeps the version it downloaded first
```

To use one fixed version in CI, name it: `uvx uvtask@X.Y.Z check`. The versions are on
[PyPI](https://pypi.org/project/uvtask/#history).

## Next steps

- [Write scripts](scripts.md)
- [Run scripts in parallel](parallel.md)
- [Use uvtask in CI](recipes.md)
