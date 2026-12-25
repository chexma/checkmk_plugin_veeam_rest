#!/usr/bin/env bash
# Check the development setup from the host: wrapper, container, host tools.
# Needs the running devcontainer. Changes nothing in the workspace except the
# links in .checkmk/ (not tracked).
#
#   .devcontainer/selftest.sh
set -uo pipefail

cd "$(dirname "$0")/.." || exit 1
site=$PWD/.devcontainer/site
tmp=$(mktemp -d)
trap 'rm -r "$tmp"' EXIT
failed=0

check() {
    # check <description> <expected> <actual>
    if [[ "$2" == "$3" ]]; then
        echo "ok    $1"
    else
        printf 'FAIL  %s\n      expected: %s\n      actual:   %s\n' "$1" "$2" "$3"
        failed=1
    fi
}
rc() { "$@" >/dev/null 2>&1 </dev/null; echo $?; }

# Without a container nothing below can work
"$site" true || exit 1
if [[ "$(rc "$site" omd status)" != 0 ]]; then
    echo "The site is not running (yet). See /omd/sites/cmk/var/log/devcontainer-poststart.log in it." >&2
    exit 1
fi

# The slow checks don't depend on each other: run them at the same time, their
# results are evaluated below.
sources=$("$site" --sync-src)
printf 'from cmk.agent_based.v2 import CheckPlugin, Result\n' >"$tmp/good.py"
printf 'from cmk.agent_based.v2 import NoSuchThing\n' >"$tmp/bad.py"
name=$(basename "$PWD")
rc "$site" mkp list >"$tmp/mkp" &
rc "$site" cmk -U >"$tmp/config" &
rc .devcontainer/test-fast.sh --types "$tmp/good.py" >"$tmp/types-good" &
rc .devcontainer/test-fast.sh --types "$tmp/bad.py" >"$tmp/types-bad" &
docker run --rm --network checkmk-dev curlimages/curl -sL -o /dev/null -w '%{http_code}' \
    "http://$name:5000/cmk/" >"$tmp/network" 2>/dev/null &
wait

echo "# Wrapper"
check "runs as site user" cmk "$("$site" whoami)"
# shellcheck disable=SC2016
check "arguments are passed unchanged" "<a b><\$HOME><it's><>" "$("$site" printf '<%s>' 'a b' '$HOME' "it's" '')"
check "stdin is passed" hello "$(echo hello | "$site" cat)"
check "exit code is passed" 7 "$(rc "$site" bash -c 'exit 7')"
check "keeps the subdirectory" .devcontainer "$(cd .devcontainer && basename "$("$site" pwd)")"
check "refuses mkp release" 4 "$(rc "$site" mkp release foo 1.0)"
check "refuses mkp disable in bash -c" 4 "$(rc "$site" bash -c 'cd /; mkp  disable foo')"
check "allows mkp list" 0 "$(cat "$tmp/mkp")"
mkdir -p "$tmp/other/.devcontainer"
cp "$site" "$tmp/other/.devcontainer/"
check "no container: exit code 3" 3 "$(rc "$tmp/other/.devcontainer/site" true)"
sed -E 's/("VARIANT": *")[^"]+/\19.9.9/' .devcontainer/devcontainer.json >"$tmp/other/.devcontainer/devcontainer.json"
check "unknown version: no sources linked" "3 no" \
    "$(rc "$tmp/other/.devcontainer/site" --sync-src) $([[ -e "$tmp/other/.checkmk" ]] && echo yes || echo no)"

echo "# Container"
check "GUI answers" 200 "$(curl -sL -o /dev/null -w '%{http_code}' "$("$site" --url)")"
# shellcheck disable=SC2016
check "automation helper answers" 200 "$("$site" bash -c 'curl -s -o /dev/null -w "%{http_code}" -m 20 \
    --unix-socket "$OMD_ROOT/tmp/run/automation-helper.sock" http://localhost/health')"
check "reachable by name in the network checkmk-dev" 200 \
    "$(cat "$tmp/network")"
if [[ "$("$site" omd config show CORE)" == cmc ]]; then
    check "reduced number of fetchers" 3 "$("$site" pgrep -cf 'bin/fetcher')"
fi
check "config generation works" 0 "$(cat "$tmp/config")"

echo "# Host tools"
hook() { echo "{\"tool_input\": {\"file_path\": \"$1\"}}" | CLAUDE_PROJECT_DIR=$tmp/project .claude/hooks/format-python.sh; }
mkdir -p "$tmp/project/.devcontainer"
cp .devcontainer/requirements-tools.txt "$tmp/project/.devcontainer/"
cp pyproject.toml "$tmp/project/"
printf "import sys\nimport os\nx = {  'a':1 }\n" >"$tmp/project/a.py"
hook "$tmp/project/a.py"
check "hook formats" "$(printf 'import os\nimport sys\n\nx = {"a": 1}')" "$(cat "$tmp/project/a.py")"
echo "def broken(:" >"$tmp/project/b.py"
check "hook reports syntax errors" 2 "$(hook "$tmp/project/b.py" >/dev/null 2>&1; echo $?)"
echo "x = {  'a':1 }" >"$tmp/outside.py"
hook "$tmp/outside.py"
check "hook leaves files outside the project alone" "x = {  'a':1 }" "$(cat "$tmp/outside.py")"
check "Checkmk sources are linked" "$sources" "$(readlink .checkmk/src)"
check "type check knows the Checkmk API" 0 "$(cat "$tmp/types-good")"
check "type check finds wrong imports" 1 "$(cat "$tmp/types-bad")"

exit "$failed"
