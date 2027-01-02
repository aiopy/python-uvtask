---
title: Command line reference
description: Every uvtask option, exit code and environment variable.
---

# Command line reference

```text
uvtask [OPTIONS] <SCRIPT> [ARGS]...
```

Options go before the name of the script. Everything after it is for the script: its
[named arguments](arguments.md#named-arguments), and the ones that are [forwarded](arguments.md).

## Commands

| Command | What it does |
|---------|--------------|
| `uvtask` | List the scripts |
| `uvtask <SCRIPT> [ARGS]...` | Run a script |
| `uvtask help` | List the scripts |
| `uvtask help <SCRIPT>` | Show the description of a script, what it runs and its arguments |

## Options

| Option | What it does |
|--------|--------------|
| `-q`, `--quiet` | Hide the standard output of the commands. `-qq` also hides their errors and those of uvtask |
| `-v`, `--verbose` | Show each command before it runs, and its exit code |
| `--no-hooks`, `--ignore-scripts` | Skip the [hooks](hooks.md) |
| `--color <WHEN>` | Use color: `auto` (default), `always` or `never` |
| `--completion <SHELL>` | Print the script that sets up [tab completion](completion.md): `bash`, `zsh`, `fish` or `powershell` |
| `--migrate <TOOL>` | Print the scripts that replace the tasks of another tool: [`just`](migration.md#from-just) |
| `--write` | With `--migrate`, add them to `pyproject.toml` |
| `-V`, `--version` | Print the version |
| `-h`, `--help` | Print the help |

## Exit codes

| Code | Meaning |
|------|---------|
| 0 | Every command passed |
| 1 | No script was given, it does not exist, its named arguments are not valid, or `pyproject.toml` is missing or not valid |
| 2 | An option of uvtask is not valid |
| 130 | You pressed Ctrl-C |
| 128 + N | Signal N ended the command, on Linux and macOS |
| Any other | The exit code of the command that failed |

A command can also exit with 1, 2 or 130 on its own.

## Environment variables

| Variable | Effect on uvtask |
|----------|------------------|
| `NO_COLOR` | Turns its colors off |
| `FORCE_COLOR` | Turns its colors on, also when the output is not a terminal |

`--color` wins over both. Commands see the variables too.
