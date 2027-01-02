---
title: Use uvtask with AI coding agents
description: A snippet for AGENTS.md so that AI coding agents run your project's uvtask scripts, and llms.txt files with the whole documentation.
---

# AI coding agents

Named scripts help coding agents as much as people. Instead of guessing how your project runs its tests, an agent lists
the scripts and runs the same one as you and your CI.

## Tell the agent about your scripts

Paste this into the `AGENTS.md` of your project, or the file that your agent reads:

```markdown title="AGENTS.md"
## Commands

This project defines its commands in `[tool.run-script]` in `pyproject.toml` and runs them with uvtask.

- List them: `uvx uvtask --help`
- See what one runs: `uvx uvtask help <script>`
- Run one: `uvx uvtask <script>`. Arguments after the name go to the command: `uvx uvtask test -k login`
- Before you finish a change, run `uvx uvtask check`.
- To add a command, add a script with a `description`. Do not create a Makefile or a shell script for it.

Documentation: https://aiopy.github.io/python-uvtask/llms.txt
```

Change `check` to the name of your own script.

## Why it works well for agents

- **Descriptions.** `description` is where you tell the agent when to use a script.
- **Exit codes.** uvtask exits with the code of the command that failed and names the script.
- **Less output.** `uvtask -q <script>` hides what the commands print to standard output and keeps the errors. Use it for
  tools that report problems there, since pytest and Ruff print theirs to standard output.
- **No colors in the way.** When the output is not a terminal, uvtask prints plain text.

A coding agent that runs a script runs the code of the project, like you do. See the [security model](security.md).

## Documentation for language models

This site is also published as plain text:

| File | What it has |
|------|-------------|
| [llms.txt](https://aiopy.github.io/python-uvtask/llms.txt) | The key facts and a link to each page |
| [llms-full.txt](https://aiopy.github.io/python-uvtask/llms-full.txt) | The whole documentation in one file |

Each page also has a Markdown copy, linked from `llms.txt`.
