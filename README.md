# uvtask: a fast task runner for uv

[![PyPI version](https://img.shields.io/pypi/v/uvtask.svg)](https://pypi.org/project/uvtask/)
[![License](https://img.shields.io/pypi/l/uvtask.svg)](https://github.com/aiopy/python-uvtask/blob/main/LICENSE)
[![Python versions](https://img.shields.io/pypi/pyversions/uvtask.svg)](https://pypi.org/project/uvtask/)
[![CI](https://github.com/aiopy/python-uvtask/actions/workflows/ci.yml/badge.svg)](https://github.com/aiopy/python-uvtask/actions/workflows/ci.yml)
[![Downloads](https://static.pepy.tech/badge/uvtask)](https://pepy.tech/project/uvtask)

**The scripts section that `pyproject.toml` is missing.** Name your project's commands once, and run them anywhere that
has [uv](https://docs.astral.sh/uv/). Like `npm run`, for Python, with nothing to install and zero dependencies.

```toml
# pyproject.toml
[tool.run-script]
lint = "uv run ruff check ."
types = "uv run ty check ."
test = "uv run pytest"
check = { command = ["lint", "types", "test"], parallel = true, description = "Run every check at once" }
```

```shell
uvx uvtask check
```

![uvtask runs three checks at the same time, labels each line of output and suggests the right command after a typo](https://raw.githubusercontent.com/aiopy/python-uvtask/main/docs/assets/demo.svg)

**[Documentation](https://aiopy.github.io/python-uvtask/)** ·
[Get started](https://aiopy.github.io/python-uvtask/getting-started/) ·
[Configuration](https://aiopy.github.io/python-uvtask/configuration/) ·
[Comparison](https://aiopy.github.io/python-uvtask/comparison/) ·
[Migrate](https://aiopy.github.io/python-uvtask/migration/) ·
[For AI agents](https://aiopy.github.io/python-uvtask/ai-agents/)

## Why uvtask

- **Nothing to install.** `uvx uvtask` works on a fresh clone, on a colleague's laptop and in CI.
- **Zero dependencies.** None in uvtask, and none added to your project.
- **Fast.** Once installed, it adds about 25 ms to your command. [See the benchmark](#benchmark).
- **In order or in parallel.** Chain scripts by name, or run them at once with `parallel = true`.
- **Named arguments and variables.** `uvtask deploy --env prod`, with defaults, choices and safe quoting.
- **Hooks.** `pre-test` and `post-test` run around `test`. `pretest`, as in npm, and `pre_test`, as in taskipy, work too.
- **Cross-platform.** `env` and `cwd` per script, without shell syntax. Tested on Linux, macOS and Windows.
- **Easy to move to.** It understands the task keys of
  [Poe the Poet and taskipy](https://aiopy.github.io/python-uvtask/migration/).
- **Clear errors.** It names the script that failed, suggests the command you meant and warns about misspelled keys.
- **At home in your terminal.** Help that looks like uv's, and tab completion for Bash, Zsh, Fish and PowerShell.

## Quick start

Add scripts to your `pyproject.toml`, as above, and run them:

```shell
uvx uvtask                       # list the scripts
uvx uvtask check                 # run one
uvx uvtask test -k login -x      # everything after the name goes to the command
```

For daily use, install it once:

```shell
uv tool install uvtask
uvtask check
```

## What you can write

```toml
[tool.run-script]
# A command
format = "uv run ruff format ."

# With a description for the help
lint = { command = "uv run ruff check .", description = "Check code quality" }

# A chain: other scripts by name, or commands, in order
release = ["check", "uv build", "uv publish"]

# At the same time, with the name of the script before each line of output
check = { command = ["lint", "test"], parallel = true }

# Environment variables and working directory, the same on every platform
test = { command = "uv run pytest", env = { APP_ENV = "test" }, cwd = "backend" }

# Named arguments, quoted for you: uvtask deploy --env prod
deploy = { command = "./deploy.sh {env}", args = { env = { choices = ["staging", "prod"] } } }

# Hooks, by name
pre-test = "docker compose up --detach --wait db"
post-test = "uv run coverage report"

# Variables for every command: "uv run mypy {paths}"
[tool.uvtask.vars]
paths = "src tests"
```

Each one has its page in the documentation: [scripts](https://aiopy.github.io/python-uvtask/scripts/),
[parallel](https://aiopy.github.io/python-uvtask/parallel/), [hooks](https://aiopy.github.io/python-uvtask/hooks/),
[environment](https://aiopy.github.io/python-uvtask/environment/),
[arguments](https://aiopy.github.io/python-uvtask/arguments/),
[variables](https://aiopy.github.io/python-uvtask/variables/) and
[tab completion](https://aiopy.github.io/python-uvtask/completion/). There are also
[recipes](https://aiopy.github.io/python-uvtask/recipes/) for GitHub Actions, GitLab CI, pre-commit and monorepos.

## In your editor

The [vscode-uvtask](https://github.com/aiopy/vscode-uvtask) extension lists and runs your scripts from the sidebar of VS
Code and Cursor:

```shell
code --install-extension aiopy.uvtask     # VS Code
cursor --install-extension aiopy.uvtask   # Cursor
```

## For AI coding agents

Agents work better when they do not have to guess your commands. Paste
[this snippet](https://aiopy.github.io/python-uvtask/ai-agents/) into your `AGENTS.md`, or give them the documentation as
text: [llms.txt](https://aiopy.github.io/python-uvtask/llms.txt) or
[llms-full.txt](https://aiopy.github.io/python-uvtask/llms-full.txt).

## Benchmark

Time to run a task that does nothing, which is what each tool adds to your own command:

| Tool | Mean |
|------|-----:|
| make | 3 ms |
| just 1.60.0 | 3 ms |
| **uvtask** | **25 ms** |
| **uvx uvtask** | **61 ms** |
| taskipy 1.14.1 | 62 ms |
| Poe the Poet 0.49.0 | 105 ms |
| Hatch 1.18.2 (`hatch run`) | 167 ms |

`make` and `just` are native binaries. Starting Python alone takes 15 ms of the other rows. Measured with
[hyperfine](https://github.com/sharkdp/hyperfine) (100 runs, warm cache) and Python 3.13 on a 4-core Linux VM. Run it
yourself with [benchmarks/run.sh](https://github.com/aiopy/python-uvtask/blob/main/benchmarks/run.sh).

uvtask is small on purpose: no conditions, file watching or typed arguments. If you need them,
[the comparison](https://aiopy.github.io/python-uvtask/comparison/) says which tool has them.

## Security

uvtask runs the commands in `pyproject.toml`, so trust that file like a `Makefile` or an npm script. Forwarded arguments are
quoted and never run as commands. Read the [security model](https://aiopy.github.io/python-uvtask/security/).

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

Preview the documentation, which lives in [docs](https://github.com/aiopy/python-uvtask/tree/main/docs):

```shell
uvx uvtask docs
```

## Contributing

Contributions are welcome. [Open an issue](https://github.com/aiopy/python-uvtask/issues) to talk about a change, or send a
pull request.

## License

[MIT](https://github.com/aiopy/python-uvtask/blob/main/LICENSE) © uvtask contributors

uvtask is an independent project, not made by or affiliated with Astral. Thanks to the Astral team for `uv`, `ruff` and
`ty`.
