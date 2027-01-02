---
title: Forward arguments to a script, or give them a name
description: Extra arguments after a uvtask script name go to its command, and named arguments with defaults and choices go where you put them, correctly quoted on Linux, macOS and Windows.
---

# Arguments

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

## Named arguments

When a value does not go at the end, or a command needs it twice, declare it in `args` and write its name in braces:

```toml
[tool.run-script.deploy]
command = ["docker build --tag app:{tag} .", "./deploy.sh {env} app:{tag}"]
description = "Build and deploy the application"
args = { env = { choices = ["staging", "prod"], description = "Where to deploy" }, tag = "latest" }
```

```shell
uvtask deploy --env prod             # tag is "latest"
uvtask deploy --env=staging --tag v2
```

- A string is the default value. A table can have `default`, `description` and `choices`.
- An argument without a default is required. uvtask stops before it runs anything if it is missing or is not one of the
  `choices`. Do that for values that matter, since a misspelled `--evn prod` is forwarded like any other argument.
- Values are text, and there are no flags or short names.
- `uvtask help deploy` lists the arguments, and [Tab](completion.md) completes their names and choices.

Anything else you type is still forwarded to the end of each command. After `--`, everything is.

### Where values can go

A value is quoted for the place where you write it, so `{env}`, `"{env}"` and `"--env={env}"` all receive it as you typed
it, and it cannot run as a command.

!!! warning "Not inside code"

    In `python -c "print('{name}')"` or `sh -c "echo {name}"`, the value becomes part of a program that another
    interpreter reads, and quotes for the shell do not help there. Pass it as an argument of that program instead:
    `python -c "import sys; print(sys.argv[1])" {name}`.

### Chains and hooks

A referenced script or a [hook](hooks.md) gets the value too if it declares an argument with the same name:

```toml
[tool.run-script]
release = { command = ["build", "push"], args = { tag = {} } }
build = "uv build"
push = { command = "./push.sh {tag}", args = { tag = "dev" } }
pre-release = { command = "git rev-parse {tag}", args = { tag = {} } }
```

`uvtask release --tag v2` checks the tag `v2` and pushes it. `build` does not see `--tag`, because `release` used it. On
its own, `uvtask push` uses `dev`.
