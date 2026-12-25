#!/usr/bin/env bash
# Runs on every container start (postStartCommand), including restarts of an
# existing container. Output: ~/var/log/devcontainer-poststart.log
# Everything here must be safe to run repeatedly.
set -Eeuo pipefail

# Site environment (its .profile needs nounset off)
set +u
source /omd/sites/cmk/.profile
set -u

WORKSPACE_DIR="${WORKSPACE:-$(cd "$(dirname "$0")/.." && pwd)}"

# Stale PID files from the previous container run would keep services from starting
find "$OMD_ROOT/tmp" -type f -name "*.pid" -delete || true

# Register the workspace's MKP manifest (file "package" in the repo root) so
# `mkp package` / build.sh can use it.
PKG_DIR="$OMD_ROOT/var/check_mk/packages"
pkg_file="$WORKSPACE_DIR/package"
if [[ -f "$pkg_file" ]]; then
  if pkg_name=$(python3 -c "import ast,sys; print(ast.literal_eval(open(sys.argv[1]).read())['name'])" "$pkg_file"); then
    if [[ ! -e "$PKG_DIR/$pkg_name" ]]; then
      ln -s "$pkg_file" "$PKG_DIR/$pkg_name"
      echo "Registered MKP package manifest: $pkg_name"
    fi
  else
    echo "WARNING: could not read package name from $pkg_file"
  fi
fi

# Start the site (restart also covers a half-started site after a container restart).
# The timeout is only for a hanging start: emulated and on a busy host a normal
# start can take minutes, and the second attempt begins from scratch.
timeout 600s omd restart || omd restart

cmk-update-license-usage || true

omd status || true
