---
title: "uvtask compared with Poe the Poet, taskipy, Hatch, just and make"
description: An honest comparison of Python task runners for uv projects, with features, a benchmark and when to pick each one.
---

# uvtask and the alternatives

uvtask does one thing: it gives names to the commands of a project that uses uv. Others do more, and sometimes more is
what you need.

| | uvtask | Poe the Poet | taskipy | Hatch scripts | just | make |
|---|---|---|---|---|---|---|
| Scripts in `pyproject.toml` | Yes | Yes | Yes | Yes | No, `justfile` | No, `Makefile` |
| Dependencies | None | PyYAML | psutil, colorama, tomli[^1] | Many, it is a project manager | None, binary | None, binary |
| Overhead per run | 25 ms | 105 ms | 62 ms | 167 ms | 3 ms | 3 ms |
| Chain by name | Yes | Yes | With `task NAME` | Yes | Yes | Yes |
| Parallel | Yes | Yes | No | No | Yes | Yes |
| Hooks by name | Yes | No | Yes | No | No | No |
| `env` and `cwd` per script | Yes | Yes | Only `cwd` | `env` per environment | Yes | In the shell |
| Named arguments | Yes | Yes | No | No | Yes | No |
| Templates or variables | Yes | Yes | Yes | Yes | Yes | Yes |

[^1]: And mslex on Windows.

Checked in January 2027 against the documentation of each project. If something is out of date,
[tell us](https://github.com/aiopy/python-uvtask/issues).

## When to pick each one

- **uvtask**: you use uv and want what `npm run` gives you, with nothing to install or learn.
- **[Poe the Poet](https://poethepoet.natn.io/)**: you want typed or positional arguments, tasks that call Python functions,
  `.env` files or a graph of dependencies.
- **[taskipy](https://github.com/taskipy/taskipy)**: you already use it and it does what you need.
- **[Hatch](https://hatch.pypa.io/)**: Hatch already manages your environments.
- **[just](https://just.systems/)**: your project is not only Python and everyone can install a binary. If that
  changes, [uvtask converts the justfile](migration.md#from-just).
- **make**: you build files from other files.
- **`uv run` alone**: you have one or two short commands.

## Benchmark

Time to run a task that does nothing (`true`), which is what each tool adds to your own command:

| Tool | Mean |
|------|-----:|
| make | 3 ms |
| just 1.60.0 | 3 ms |
| **uvtask** | **25 ms** |
| **uvx uvtask** | **61 ms** |
| taskipy 1.14.1 | 62 ms |
| Poe the Poet 0.49.0 | 105 ms |
| Hatch 1.18.2 (`hatch run`) | 167 ms |

`make` and `just` are native binaries. Starting Python alone takes 15 ms of the other rows.

Measured with [hyperfine](https://github.com/sharkdp/hyperfine) (100 runs, warm cache) and Python 3.13 on a 4-core Linux
VM. Your numbers will differ. Run it yourself with
[benchmarks/run.sh](https://github.com/aiopy/python-uvtask/blob/main/benchmarks/run.sh).
