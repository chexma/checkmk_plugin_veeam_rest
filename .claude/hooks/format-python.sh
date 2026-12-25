#!/usr/bin/env bash
# PostToolUse hook: format Python files Claude edited with the pinned
# black/isort (requirements-tools.txt), so its changes are CI-clean right away.
# On the host the tools come from uv, not from PATH: a Homebrew black of
# another version formats differently.
# PostToolUse cannot block; exit 2 only shows the message to Claude.
set -uo pipefail

file=$(jq -r '.tool_input.file_path // empty')
[[ "$file" == *.py && -f "$file" ]] || exit 0

# pyproject.toml in the project root holds the black/isort settings
root=$(cd "${CLAUDE_PROJECT_DIR:-.}" && pwd -P) || exit 0
cd "$root" || exit 0
[[ "$(cd "$(dirname "$file")" && pwd -P)/" == "$root"/* ]] || exit 0

if [[ -d /omd/sites/cmk ]]; then
    run=()
elif command -v uv >/dev/null; then
    # Not older than the site's Python: black parses the code with it
    run=(uv run -q --no-project --python ">=3.13"
        --with-requirements .devcontainer/requirements-tools.txt)
else
    echo "format-python: $file not formatted, uv not found (brew install uv)" >&2
    exit 2
fi
if ! { ${run[@]+"${run[@]}"} isort -q "$file" && ${run[@]+"${run[@]}"} black -q "$file"; }; then
    echo "format-python: black/isort failed on $file" >&2
    exit 2
fi
