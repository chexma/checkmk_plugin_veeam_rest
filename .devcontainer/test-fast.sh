#!/usr/bin/env bash
# Unit tests and type checking on the host, without the emulated container:
#
#   .devcontainer/test-fast.sh [pytest args...]    # e.g. -k name, -n0
#   .devcontainer/test-fast.sh --types [files...]  # pyright, default: plugins/
#
# Uses the site's Checkmk sources, Python version and package versions (see
# site --sync-src). For quick feedback only: .devcontainer/ci.sh in the
# container decides, and tests that need the site or compiled Checkmk modules
# run only there.
set -euo pipefail

PYRIGHT_VERSION=1.1.414

cd "$(dirname "$0")/.."
command -v uv >/dev/null || {
    echo "test-fast: uv not found (brew install uv)" >&2
    exit 2
}
.devcontainer/site --sync-src >/dev/null

src="$PWD/.checkmk/src"
export PYTHONPATH="$PWD/.checkmk/ns:$src/lib:$src/site-packages"
export PYTHONDONTWRITEBYTECODE=1
export UV_CONSTRAINT="$src/constraints.txt"
run=(uv run -q --no-project --python "$(cat "$src/python-version")"
    --with-requirements .devcontainer/requirements-fast.txt)

if [[ "${1:-}" == --types ]]; then
    shift
    exec "${run[@]}" --with "pyright==$PYRIGHT_VERSION" pyright "$@"
fi
exec "${run[@]}" pytest -n 4 "$@"
