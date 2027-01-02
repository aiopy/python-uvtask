#!/usr/bin/env bash
# Measures how long each task runner takes to run a task that does nothing (`true`).
#
# Needs uv, hyperfine and make. Everything else is installed into a temporary directory.
#   benchmarks/run.sh             measures the uvtask release on PyPI
#   benchmarks/run.sh .           measures a local checkout
#   RUNS=200 PYTHON=3.14 benchmarks/run.sh
set -euo pipefail

uvtask_source="${1:-uvtask}"
if [ -d "$uvtask_source" ]; then uvtask_source="$(cd "$uvtask_source" && pwd)"; fi
python="${PYTHON:-3.13}"
runs="${RUNS:-100}"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
export UV_TOOL_DIR="$work/tools" UV_TOOL_BIN_DIR="$work/bin" UV_COMPILE_BYTECODE=1
export HATCH_DATA_DIR="$work/hatch-data" HATCH_CACHE_DIR="$work/hatch-cache"
unset VIRTUAL_ENV
export PATH="$UV_TOOL_BIN_DIR:$PATH"

for tool in "$uvtask_source" poethepoet taskipy hatch rust-just; do
    uv tool install --quiet --python "$python" "$tool"
done

mkdir "$work/project"
cd "$work/project"
cat > pyproject.toml <<'TOML'
[project]
name = "benchmark"
version = "0.0.0"

[tool.run-script]
noop = "true"

[tool.poe.tasks]
noop = "true"

[tool.taskipy.tasks]
noop = "true"

[tool.hatch.envs.default]
skip-install = true

[tool.hatch.envs.default.scripts]
noop = "true"
TOML
printf 'noop:\n    @true\n' > justfile
printf 'noop:\n\t@true\n' > Makefile

uv tool list
hyperfine --shell=none --warmup 5 --runs "$runs" --export-markdown results.md \
    --command-name "python -c pass (floor)" "$work/tools/uvtask/bin/python -c pass" \
    --command-name "make" "make noop" \
    --command-name "just" "just noop" \
    --command-name "uvtask" "uvtask noop" \
    --command-name "uvx uvtask" "uvx --from $uvtask_source uvtask noop" \
    --command-name "taskipy" "task noop" \
    --command-name "poethepoet" "poe noop" \
    --command-name "hatch" "hatch run noop"
cat results.md
