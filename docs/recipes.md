---
title: uvtask in GitHub Actions, pre-commit and monorepos
description: Copy-paste recipes to use uvtask in GitHub Actions, GitLab CI, pre-commit and monorepos, and scripts for common Python tools.
---

# CI, pre-commit and monorepos

## A starting point

Scripts for a typical project with Ruff, ty and pytest:

```toml title="pyproject.toml"
[tool.run-script]
setup = { command = "uv sync", description = "Install the dependencies" }
format = { command = ["uv run ruff format .", "uv run ruff check --fix ."], description = "Format and fix the code" }
lint = { command = ["uv run ruff format --check .", "uv run ruff check ."], description = "Check style and errors" }
types = { command = "uv run ty check", description = "Check types" }
test = { command = "uv run pytest", description = "Run the tests" }
check = { command = ["lint", "types", "test"], parallel = true, description = "Run every check at once" }
```

uvtask's own [pyproject.toml](https://github.com/aiopy/python-uvtask/blob/main/pyproject.toml) is a larger example.

## GitHub Actions

uv is the only thing to install. CI runs the same script as you do:

```yaml title=".github/workflows/ci.yml"
name: CI
on: [push, pull_request]
permissions:
  contents: read
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7.0.1
      - uses: astral-sh/setup-uv@v10.4.2
      - run: uvx uvtask check
```

## GitLab CI

```yaml title=".gitlab-ci.yml"
check:
  image: ghcr.io/astral-sh/uv:python3.13-trixie
  script:
    - uvx uvtask check
```

## pre-commit

```yaml title=".pre-commit-config.yaml"
repos:
  - repo: local
    hooks:
      - id: lint
        name: lint
        entry: uvx uvtask lint
        language: system
        pass_filenames: false
```

## Monorepo

Put the scripts in the `pyproject.toml` at the root, and give each one its directory:

```toml title="pyproject.toml"
[tool.run-script]
"api:test" = { command = "uv run pytest", cwd = "packages/api" }
"web:test" = { command = "npm test", cwd = "packages/web" }
test = { command = ["api:test", "web:test"], parallel = true, description = "Test every package" }
```

uvtask uses the closest `pyproject.toml`, even if it has no scripts. So inside `packages/api`, if that directory has its
own, the scripts of the root are not available.

## Scripts with logic

When a script needs conditions or loops, write a Python file and let uvtask give it a name:

```toml
[tool.run-script]
release = "uv run scripts/release.py"
```

```shell
uvtask release --dry-run
```
