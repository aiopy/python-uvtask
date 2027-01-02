---
title: Variables in uvtask scripts
description: Define a value once in tool.uvtask.vars and use it in the commands of every uvtask script in pyproject.toml.
---

# Variables

Define once what several commands repeat, and write its name in braces:

```toml
[tool.uvtask.vars]
paths = "src tests"
image = "ghcr.io/acme/app"

[tool.run-script]
lint = "uv run ruff check {paths}"
types = "uv run ty check {paths}"
"image:build" = "docker build --tag {image} ."
"image:push" = "docker push {image}"
```

- Values are strings, and become part of the command as they are. Above, `{paths}` is two arguments.
- They work in commands, not in `env`, `cwd` or other variables.
- `uvtask help lint` shows the command with the values in place.
- They come from `pyproject.toml` only. For a value that changes each time, use a
  [named argument](arguments.md#named-arguments). An argument wins over a variable with the same name.

## Braces that stay

uvtask replaces `{name}` only if `name` is a variable or an argument of the script. Everything else reaches the shell
untouched: `${name}`, `{{name}}`, `{a,b}`, `{}` and the names it does not know.

If a command needs the literal text `{name}`, give your variable another name.
