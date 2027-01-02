---
title: Pre and post hooks for pyproject.toml scripts
description: Run uvtask scripts automatically before and after another one with pre-test and post-test, or in the style of npm or taskipy.
---

# Hooks

A hook is a script that runs before or after another one because of its name:

```toml
[tool.run-script]
pre-test = "docker compose up --detach --wait db"
test = "uv run pytest"
post-test = "uv run coverage report"
```

`uvtask test` runs the three in order.

| Style | Before | After |
|-------|--------|-------|
| Composer | `pre-test` | `post-test` |
| npm | `pretest` | `posttest` |
| taskipy | `pre_test` | `post_test` |

Use one style per script. Mixing them for the same script is an error.

## What runs when something fails

| What fails | Script | Post-hook | Exit code |
|------------|--------|-----------|-----------|
| Pre-hook | Does not run | Does not run | The one of the pre-hook |
| Script | | Does not run | The one of the script |
| Post-hook | | | The one of the post-hook, if the script passed |

The post-hook runs only if the script passes, as in npm.

!!! note "Changed in January 2027"

    Before, the post-hook also ran after a script that failed. If yours cleans up, move that into the script.

To clean up in any case, on Linux and macOS, use `trap` in the script:

```toml
[tool.run-script]
pre-test = "docker compose up --detach --wait db"
test = """
trap 'docker compose down' EXIT
trap 'exit 130' INT
uv run pytest
"""
```

The first `trap` runs its command when the script ends, and the second one makes Ctrl-C end it too. The exit code is still
the one of `pytest`.

## Hooks and other scripts

- A hook can reference scripts like any other: `pre-test = ["lint"]`.
- Hooks also run when the script is part of a [chain](scripts.md#chain-scripts). With `all = ["test"]`, `uvtask all` runs
  `pre-test` and `post-test` around `test`.
- Hooks do not get the [arguments](arguments.md) that you forward.
- Hooks get the [`env` and `cwd`](environment.md) of their script, unless they set their own.
- `uvtask --help` and tab completion leave hooks out. You can still run one by its name.

## Skip the hooks

```shell
uvtask --no-hooks test
```

`--ignore-scripts` does the same. The option goes before the name of the script. After it, it would be an argument for
the script, so it can never skip a hook by accident.
