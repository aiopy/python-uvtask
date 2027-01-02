---
title: Security model
description: What uvtask trusts, what it does not, and how it handles forwarded arguments, script names and pyproject.toml files of other users.
---

# Security model

uvtask runs the shell commands written in `pyproject.toml`. That file is trusted exactly like a `Makefile` or the scripts
of a `package.json`: opening a repository is safe, running one of its commands is not. In a repository that you do not
know, read a script with `uvx uvtask help <script>` before you run it, and its hooks too.

Everything else is treated as untrusted:

- **Forwarded arguments** are quoted before they reach the shell. A value such as `foo&whoami` is passed on as data and
  does not run a second command.
- **Named arguments** are quoted for the place where the command uses them. The exception is a command that puts one
  [inside code for another program](arguments.md#where-values-can-go), such as `python -c`.
- **Script names, descriptions and commands** lose their terminal control and bidirectional characters before uvtask shows
  them, so a file cannot disguise what you see in the help.
- **Scripts that are not valid** are rejected and not guessed. See the [list of errors](configuration.md#errors).
- **A `pyproject.toml` in a parent directory** is used only if it belongs to you or to root, on Linux and macOS. A file
  that another user left in a shared directory such as `/tmp` does not run. If you trust it, run uvtask from the
  directory that holds it.

Hooks are skipped only by `--no-hooks` or `--ignore-scripts` placed before the name of the script. After it, they are
arguments for the script, so an argument cannot skip a hook that guards something.

## Supply chain

uvtask has no dependencies. Releases are published to PyPI from GitHub Actions with
[Trusted Publishing](https://docs.pypi.org/trusted-publishers/), without long-lived tokens.

## Report a vulnerability

Please do not open a public issue. Write to the maintainer, whose email address is on the
[PyPI page](https://pypi.org/project/uvtask/).
