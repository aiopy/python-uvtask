---
title: uvtask FAQ and troubleshooting
description: "Answers to common questions about uvtask: does uv have a task runner, why a command is not found, how to update, .env files, Windows and more."
---

# FAQ and troubleshooting

## Does uv have a built-in task runner?

Not at the time of writing, in January 2027. There is an [open request](https://github.com/astral-sh/uv/issues/5903) for
one. uvtask fills that gap with scripts in `pyproject.toml` and `uvx`.

## How is it different from `[project.scripts]`?

`[project.scripts]` creates the commands that people get when they install your package. Each one calls a Python function.
`[tool.run-script]` names the shell commands that you use to work on the project, and is not part of the package.

## Is uvtask made by Astral?

No. It is an independent project that works well with uv, Ruff and ty.

## Do I have to add it to my dependencies?

No. `uvx uvtask` runs it in its own environment, and `uv tool install uvtask` does the same once and for all.

## Can I use it without uv?

Yes. It is a normal Python package: `pipx install uvtask`. Your scripts can run any command.

## `pytest: not found`, or the wrong version runs

Write `uv run pytest`. uvtask does not activate the virtual environment of the project.

## `uvx` runs an old version

`uvx` keeps the version it downloaded first. Run `uvx uvtask@latest` once to update it.

## `warning: ignoring unknown key`

The key is misspelled, or your version of uvtask is older than the key. The [configuration reference](configuration.md)
has the list.

## A key has no effect and there is no warning

Your version of uvtask is probably too old to know the key and to warn about it. Update it as above.

## `pyproject.toml belongs to another user`

uvtask found the file in a parent directory, and its owner is neither you nor root. That happens with mounted volumes in
containers. If you trust the file, run uvtask from the directory that holds it. See the
[security model](security.md).

## `'help' is a reserved command`

`uvtask help` is the help. Give your script another name.

## My post-hook does not run

It does not run when the script or its pre-hook fails. In any other case, check the name: `post-test`, `posttest` or `post_test` for a
script called `test`. The [hooks guide](hooks.md) has the details.

## Does it load `.env` files?

No, but uv does: `uv run --env-file .env ...`.

## Does it work on Windows?

Yes, and the tests run there. Commands run in `cmd.exe`, so multiline commands are not available. Use a list.
See [shell syntax](scripts.md#shell-syntax).

## How do I run a script of another directory?

Run uvtask from there, or use [`cwd`](environment.md#cwd) in the script.
