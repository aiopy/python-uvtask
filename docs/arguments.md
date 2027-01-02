---
title: Forward arguments to a script
description: Extra arguments after a uvtask script name go to its command, correctly quoted on Linux, macOS and Windows, including JSON and values with spaces.
---

# Forward arguments

Everything after the name of the script goes to its command. There is no `--` to remember:

```shell
uvtask test -k "login and not slow" -x
uvtask manage createsuperuser --email admin@example.com
uvtask celery-call example -k '{"kwarg": "value"}'
```

Options for uvtask itself go before the name:

```shell
uvtask -v test -v   # the first -v is for uvtask, the second one for the command
```

## Quoting

Each argument reaches the program as you typed it, with its spaces, quotes and JSON, on Linux, macOS and Windows. A value
such as `foo&whoami` stays a value and does not run a second command.

On Windows this also holds for `.cmd` programs such as `npm`. Arguments there cannot contain line breaks.

## Arguments and lists

Arguments go to **every** command of a list, and to the scripts it references:

```toml
[tool.run-script]
lint = "uv run ruff check"
format = "uv run ruff format"
fix = ["lint", "format"]
```

`uvtask fix src` runs `uv run ruff check src` and `uv run ruff format src`. If only one of the commands understands an
argument, run that script on its own.

In a [multiline command](scripts.md#multiline-commands), arguments go to the last line. [Hooks](hooks.md) never get them.
