---
title: Tab completion for Bash, Zsh, Fish and PowerShell
description: Complete uvtask script names and options with the Tab key in Bash, Zsh, Fish and PowerShell.
---

# Tab completion

The Tab key completes script names, with their descriptions, and options.

First install uvtask, because completion does not work with `uvx uvtask`:

```shell
uv tool install uvtask
```

Then add one line to the configuration of your shell, and open a new terminal:

**Zsh**, in `~/.zshrc`:

```shell
eval "$(uvtask --completion zsh)"
```

**Bash**, in `~/.bashrc`:

```shell
eval "$(uvtask --completion bash)"
```

**Fish**, in `~/.config/fish/config.fish`:

```shell
uvtask --completion fish | source
```

**PowerShell**, in `$PROFILE`:

```powershell
uvtask --completion powershell | Out-String | Invoke-Expression
```

After the name of a script, Tab completes its [named arguments](arguments.md#named-arguments), their choices and file
names. [Hooks](hooks.md) are left out, like in `uvtask --help`.

If nothing appears, check that `uvtask` on its own lists scripts in that directory. Completion stays silent when
`pyproject.toml` is missing or not valid.
