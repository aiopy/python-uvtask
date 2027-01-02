# uvtask

[![image](https://img.shields.io/pypi/v/uvtask.svg)](https://pypi.python.org/pypi/uvtask)
[![image](https://img.shields.io/pypi/l/uvtask.svg)](https://pypi.python.org/pypi/uvtask)
[![image](https://img.shields.io/pypi/pyversions/uvtask.svg)](https://pypi.python.org/pypi/uvtask)
[![Actions status](https://github.com/aiopy/python-uvtask/actions/workflows/ci.yml/badge.svg)](https://github.com/aiopy/python-uvtask/actions)
[![PyPIDownloads](https://static.pepy.tech/badge/uvtask)](https://pepy.tech/project/uvtask)

A task runner for `pyproject.toml` scripts, optimized for the uv workflow.

Define commands once in TOML, run them with `uvx uvtask` from any machine — zero runtime dependencies in your project.

Editor sidebar for VS Code and Cursor: [aiopy/vscode-uvtask](https://github.com/aiopy/vscode-uvtask).

## Why uvtask

- **Run anywhere with `uvx`** — no install required; zero runtime dependencies
- **Scripts live in `pyproject.toml`** — under `[tool.run-script]` or `[tool.uvtask.run-script]`
- **Compose pipelines without shell glue** — chain commands by referencing other script names, in order or in parallel
- **Pre/post hooks** — Composer-style (`pre-test` / `post-test`) or NPM-style (`pretest` / `posttest`)
- **uv-like CLI** — colored output, structured help, and typo suggestions for unknown commands
- **Forward arguments safely** — extra CLI args pass through to the underlying command, including JSON and values with spaces

Pick uvtask when you want npm/composer-style project scripts in Python, with a CLI that feels at home next to `uv`, `ruff`, and `ty`.

## Quick Start

**1. Add scripts to `pyproject.toml`:**

```toml
[tool.run-script]
lint = "uv run ruff check ."
test = "uv run pytest"
check = ["lint", "test"]
```

**2. Run them:**

```shell
uvx uvtask check
uvx uvtask test -k integration   # args forwarded to pytest
```

For daily use, install once with `uv tool install uvtask`, then run `uvtask` directly.

## Editor extension (VS Code & Cursor)

List and run scripts from the sidebar with the [vscode-uvtask](https://github.com/aiopy/vscode-uvtask) extension (`aiopy.uvtask`):

```shell
# Cursor
cursor --install-extension aiopy.uvtask

# VS Code
code --install-extension aiopy.uvtask
```

Or install a `.vsix` from [Releases](https://github.com/aiopy/vscode-uvtask/releases) via **Extensions: Install from VSIX…**. Full steps: [install guide](https://github.com/aiopy/vscode-uvtask#install).

## Features

### Configuration formats

Scripts support several TOML shapes:

```toml
[tool.run-script]
# Simple string
format = "uv run ruff format ."

# With description (shown in help)
lint = { command = "uv run ruff check .", description = "Check code quality" }

# Multiple commands run in sequence
check = ["lint", "test"]

# Multiline commands
deploy = """
echo 'Building...'
uv build
echo 'Done!'
"""
```

Multiline commands need a Unix shell. On Windows, `cmd.exe` would run only their first line, so `uvtask` stops with
an error. Use a list of commands there.

`uvtask` uses the closest `pyproject.toml`, starting in the current directory and going up through its parents.
Scripts run from the directory that holds it. On Linux and macOS, a file found in a parent directory must belong
to you or to root.

A key that `uvtask` does not know, such as a misspelled `descripton`, is ignored with a warning.

You can also nest scripts under `[tool.uvtask.run-script]` if you prefer a namespaced layout.

See this repository's [pyproject.toml](pyproject.toml) for a full real-world script catalog.

### Command composition

Reference other script names to build pipelines without repeating shell commands:

```toml
[tool.run-script]
lint = "uv run ruff check ."
test = "uv run pytest"
static = ["lint", "test"]
all = ["static"]
```

Running `uvx uvtask all` executes `lint` then `test`. A referenced script runs with its own hooks.

If a command fails, the rest do not run and `uvtask` exits with its code. It also names the script that failed:

```text
error: 'lint' failed with exit code 1: uv run ruff check .
```

On Linux and macOS the last command takes over the `uvtask` process, so if that one fails you see only its own output.

A script whose command is its own name, such as `pytest = "pytest"`, runs the program with that name.

### Parallel scripts

A list runs in order. Add `parallel = true` to start all its entries at the same time:

```toml
[tool.run-script]
check = { command = ["lint", "types", "test"], parallel = true }
ci = ["check", "build"]
```

Here `ci` runs the three checks at once and then `build`. Every line of output starts with the script it comes from:

```text
lint  | All checks passed!
test  | 211 passed in 3.53s
types | All checks passed!
```

- An entry that is a list itself keeps its own order, and so do its hooks.
- If an entry fails, the others still finish. `uvtask` then names every script that failed and exits with the code of
  the first one in the list.
- Ctrl-C stops all of them. If one does not stop, press it again.
- The commands cannot read from the keyboard.

### Environment and working directory

Set environment variables or another directory for a script, with the same syntax on every platform:

```toml
[tool.run-script]
test = { command = "uv run pytest", env = { DJANGO_SETTINGS_MODULE = "app.settings.test" }, cwd = "backend" }
```

- `env` values are strings, used as they are: `$NAME` is not expanded. They win over variables that are already set.
- `cwd` is relative to the directory that holds `pyproject.toml`.

Both also apply to the hooks of the script and to the scripts it references, where what they set themselves wins.

### Hooks

Define hooks that run automatically before and after a command:

```toml
[tool.run-script]
pre-test = "echo 'Setting up...'"
test = "uv run pytest"
post-test = "echo 'Cleaning up...'"
```

Both naming styles are supported:

| Style    | Pre-hook   | Post-hook   |
|----------|------------|-------------|
| Composer | `pre-test` | `post-test` |
| NPM      | `pretest`  | `posttest`  |

Hooks can reference other scripts by name, like any other script: `pre-test = ["lint"]`. They also run when
the script is part of a pipeline, so `all = ["test"]` runs `pre-test` and `post-test` around `test`. Forwarded
arguments are not passed to hooks.

Skip hooks when needed:

```shell
uvx uvtask --no-hooks test
```

### Arguments

Extra arguments after the command name are forwarded to the underlying script:

```shell
uvx uvtask test -k integration -x
uvx uvtask celery-call example -k '{"kwarg": "value"}'
```

Values with spaces and JSON are quoted correctly for the shell on both Unix and Windows, also for `.cmd` programs such
as `npm`. On Windows, arguments cannot contain line breaks.

### Tab completion

Complete script names and options with the Tab key. Install `uvtask` with `uv tool install uvtask`, then add one line to
the configuration of your shell:

| Shell | File | Line |
|-------|------|------|
| Bash | `~/.bashrc` | `eval "$(uvtask --completion bash)"` |
| Zsh | `~/.zshrc` | `eval "$(uvtask --completion zsh)"` |
| Fish | `~/.config/fish/config.fish` | `uvtask --completion fish \| source` |
| PowerShell | `$PROFILE` | `uvtask --completion powershell \| Out-String \| Invoke-Expression` |

After a script name, Tab completes file names.

### Namespaced commands

Use colons to group related commands:

```toml
[tool.run-script]
static-analysis = { command = ["static-analysis:linter", "static-analysis:types"], description = "Run all static analysis checks" }
"static-analysis:linter" = "uv run ruff check ."
"static-analysis:types" = "uv run ty check ."
```

## CLI reference

| Flag | Purpose |
|------|---------|
| `-q` / `--quiet` | Suppress stdout (stackable: `-qq` also suppresses stderr) |
| `-v` / `--verbose` | Show command and exit codes (stackable) |
| `--no-hooks` / `--ignore-scripts` | Skip pre/post hooks |
| `--color` | Control color output: `auto`, `always`, or `never` |
| `--completion` | Print the script that sets up tab completion: `bash`, `zsh`, `fish` or `powershell` |
| `help [command]` | Show the `description` of a command and what it runs |
| `-V` / `--version` | Print version |
| `-h` / `--help` | Print general help |

## Security model

`uvtask` runs the shell strings written in `pyproject.toml`, so a project's manifest is trusted
exactly like a `Makefile` or an npm script: opening a repository is safe, running one of its
commands is not. Treat `uvx uvtask <command>` in an unfamiliar repository the same way you would
treat `npm run`.

Everything else is treated as untrusted:

- **Forwarded arguments** are quoted before reaching the shell — `shlex.join` on Unix, and double quotes that hold
  in both `cmd.exe` and `.cmd` programs on Windows — so a value like `foo&whoami` is passed through as data rather
  than run as a second command.
- **Script names, descriptions and commands** are stripped of terminal control and bidirectional characters before display,
  so a manifest cannot rewrite what you see in `--help` or `uvtask help <command>`.
- **Malformed scripts are rejected** rather than coerced. A table without a `command` key, a
  non-string command, an invalid `env`, `cwd` or `parallel`, a circular reference, or a reference graph that expands past 512 commands
  fails with a config error instead of being handed to the shell.
- **A `pyproject.toml` in a parent directory** is used only if it belongs to you or to root (on Linux and macOS),
  so a file that another user left in a shared directory such as `/tmp` does not run. If you trust that file,
  run `uvtask` from the directory that holds it.

Hooks are skipped only by `--no-hooks` / `--ignore-scripts` placed *before* the command name.
The same flag after the command name is forwarded to the underlying script, so arguments meant
for a child process cannot silently bypass a guard hook.

## Comparison

| Tool | Best for | uvtask difference |
|------|----------|-------------------|
| `uv run` / `uvx` | One-off tool invocations | Named, documented project commands with hooks and composition |
| [Poe the Poet](https://github.com/nat-n/poethepoet) | Rich task runner with templating | Zero deps, `uvx`-native, uv-styled CLI |
| [Hatch scripts](https://hatch.pypa.io/) | Hatch-managed projects | Tool-agnostic `pyproject.toml` config, works with any uv project |
| npm / Composer scripts | JS / PHP ecosystems | Same mental model, Python-native |

## Benchmark

Time to run a task that does nothing (`true`), so this is the overhead each tool adds to your own command:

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

Measured with [hyperfine](https://github.com/sharkdp/hyperfine) (100 runs, warm cache) and Python 3.13 on a 4-core Linux VM.
Your numbers will differ, so run it yourself with [benchmarks/run.sh](benchmarks/run.sh), which needs `uv`, `hyperfine` and `make`.

## Development

Run the development version from a local checkout:

```shell
uvx -q --no-cache --from $PWD uvtask
```

Common project tasks:

```shell
uvx uvtask static-analysis
uvx uvtask test
```

## Contributing

Contributions are welcome! Please feel free to submit a Pull Request.

## License

[MIT](https://github.com/aiopy/python-uvtask/blob/master/LICENSE) © uvtask contributors

---

**Note:** uvtask is an independent, third-party project — not an official Astral tool. It is inspired by and designed to work seamlessly with Astral's excellent tools (`uv`, `ruff`, `ty`). We're grateful for the work the Astral team does for the Python ecosystem.
