---
title: Run pyproject.toml scripts in parallel
description: Add parallel = true to a uvtask script to run linters, type checks and tests at the same time, with labelled output and a reliable exit code.
---

# Run scripts in parallel

A list runs in order. Add `parallel = true` to start all its entries at the same time:

```toml
[tool.run-script]
lint = "uv run ruff check ."
types = "uv run ty check ."
test = "uv run pytest"
check = { command = ["lint", "types", "test"], parallel = true }
```

Every line of output starts with the script it comes from:

```text
lint  | All checks passed!
types | All checks passed!
test  | 211 passed in 3.53s
```

An entry that is a command and not the name of a script is labelled with its position, such as `check:2`.

## Mix parallel and in order

Lists of both kinds can contain each other:

```toml
[tool.run-script]
check = { command = ["lint", "types", "test"], parallel = true }
build = "uv build"
ci = ["check", "build"]
lint = "uv run ruff check ."
types = "uv run ty check ."
test = "uv run pytest"
```

`ci` runs the three checks at once and then `build`, if all of them passed. In the other direction, an entry of a parallel
script that is a list itself keeps its own order, and so do its [hooks](hooks.md).

## When something fails

If an entry fails, the others still finish, so one run shows you every problem. uvtask then names each script that failed
and exits with the code of the first one in the list:

```text
error: 'lint' failed with exit code 1: uv run ruff check .
error: 'test' failed with exit code 1: uv run pytest
```

## Good to know

- Ctrl-C stops all the commands. If one does not stop, press it again.
- The commands cannot read from the keyboard, so keep prompts and debuggers out of parallel scripts.
- uvtask sets `FORCE_COLOR` when your terminal shows colors, because the commands write to a pipe and would
  turn theirs off. A `FORCE_COLOR` that you set yourself wins.
- All the entries start at once, with no limit on how many run together.
- Do not put together scripts that write the same files, such as a formatter and a linter that fixes code.
