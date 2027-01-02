---
title: Configuration reference
description: "Reference of every uvtask key in pyproject.toml: command, description, args, env, cwd, parallel, ignore_fail and vars, with types, defaults and validation rules."
---

# Configuration reference

## Tables

| Table | Use |
|-------|-----|
| `[tool.run-script]` | The usual place |
| `[tool.uvtask.run-script]` | The same, under the name of the tool |
| `[tool.uvtask.vars]` | [Variables](variables.md), for the scripts of either table |

If both exist, uvtask reads only `[tool.uvtask.run-script]`.

## Script

```toml
[tool.run-script]
string = "echo one command"
list = ["string", "echo another command"]
table = { command = ["string", "list"], description = "With options", parallel = true }
```

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `command` | string or list | required | What to run. An entry of a list that is the name of a script runs that script |
| `description` | string | none | Shown in the help and in tab completion |
| `args` | table | `{}` | [Named arguments](#arguments) |
| `env` | table of strings | `{}` | [Environment variables](environment.md), used as they are |
| `cwd` | string | the directory of `pyproject.toml` | [Working directory](environment.md#cwd), relative to that one |
| `parallel` | boolean or list | `false` | [Run the entries at the same time](parallel.md). Needs a list in `command`, or is the list itself |
| `ignore_fail` | boolean, `"return_zero"` or `"return_non_zero"` | `false` | [Let the other entries finish](parallel.md#when-something-fails) when one fails. Only for parallel scripts |

A key that uvtask does not know is ignored with a warning.

### Other names

These keys work as in [Poe the Poet](migration.md#from-poe-the-poet), to make it easier to move from it:

| Key | Same as |
|-----|---------|
| `cmd` | `command` with a string that is never the name of a script. Several lines are joined into one command |
| `shell` | `command` with a string that is never the name of a script |
| `sequence` | `command` with a list |
| `help` | `description` |

An entry of a list can also be `{ cmd = "..." }` or `{ shell = "..." }`, with no other keys.

## Arguments

Each entry of `args` is a [named argument](arguments.md#named-arguments). It is a string with the default value, or a
table:

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `default` | string | none | The value when it is not given. Without it, the argument is required |
| `description` | string | none | Shown in the help and in tab completion |
| `choices` | list of strings | any value | The only values that are accepted |

Here a key that uvtask does not know is an error.

## Names

- `help` is reserved.
- A name with a colon, a space or a dot needs quotes in TOML: `"db:migrate"`.
- Arguments and variables are made of letters, digits, `_` and `-`, and do not start with a digit or a dash.
- `pre-NAME`, `preNAME` and `pre_NAME`, and the same with `post`, are [hooks](hooks.md) if a script called `NAME` exists.

## Errors

uvtask checks the whole table before it runs anything. It stops with exit code 1 and a message that starts with
`error: invalid pyproject.toml` if:

- the file is not valid TOML or is larger than 5 MiB
- a table has no `command`, has two keys that mean the same, or has a key of the wrong type
- `parallel` is used without a list
- scripts reference each other in a circle
- a script expands to more than 512 commands, or to more than 64 levels of references

## Which `pyproject.toml`

The closest one, starting in the current directory and going up through its parents. Scripts run from the directory that
holds it.

On Linux and macOS, a file found in a parent directory must belong to you or to root. The
[security model](security.md) explains why.
