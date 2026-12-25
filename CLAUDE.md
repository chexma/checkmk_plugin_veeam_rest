# CLAUDE.md

This file provides guidance to Claude Code when working with code in this repository.

## Project

This file is generic and tracked by git (it comes from the template). All
plugin-specific context (purpose, external system, architecture,
conventions, notes) lives in `CLAUDE.local.md` in the repo root, which is
**not** tracked. Put new plugin knowledge there, never into this file. If
`CLAUDE.local.md` is missing, tell the user. The package name is `name` in
`package`; `<name>` below stands for it.

Use the `checkmk-plugin-dev` skill (installed as Claude Code plugin
`checkmk-plugin-dev@chexma-checkmk`) for CheckMK API references and templates.

## Environment

You run on the host (macOS/Linux). Checkmk runs in the plugin's devcontainer:
the official `checkmk/check-mk-<edition>` image with a running site `cmk`.
Edition and version are set in `.devcontainer/devcontainer.json` (build args).

| Where | What |
|---|---|
| Host, directly | editing, `git`, `gh`, `docker`, test systems, `test-fast.sh` |
| Site, via `.devcontainer/site <command>` | `cmk`, `mkp`, `omd`, `cmk-validate-plugins`, `ci.sh`, `build.sh`, `test-host.sh` |

`.devcontainer/site` runs a command as site user `cmk` in the same directory of
the workspace; arguments, stdin and exit code are passed through. Host paths
don't exist in the site: pass paths relative to the current directory.

- No container running (exit code 3): start it with
  `npx -y @devcontainers/cli@latest up --workspace-folder .`
- GUI: `.devcontainer/site --url` (`cmkadmin`/`cmkadmin`); the port can change
  when the container restarts.
- After changes in `.devcontainer/` the container must be rebuilt (same command
  with `--remove-existing-container`). This deletes the site with its hosts and
  rules: ask the user first.

Checkmk's own source code is in `.checkmk/src/`, created by
`.devcontainer/site --sync-src`. Look there instead of guessing an API; don't
change it, all plugins share it. `.checkmk/src/site-packages/cmk/` has the plugin
APIs since 2.5 (`agent_based/v2`, `rulesets/v1`, `graphing/v1`, ...),
`.checkmk/src/lib/cmk/` the rest, e.g. the shipped plugins in `plugins/`. It is
a symlink: search with a trailing slash (`grep -rn pattern .checkmk/src/`).

Workspace directories are bind-mounted into the site:

| Workspace | Site path |
|---|---|
| `plugins/` | `~/local/lib/python3/cmk_addons/plugins/` |
| `lib/` | `~/local/lib/python3/cmk/` |
| `plugins_legacy/` | `~/local/share/check_mk/` |
| `agents/` | `~/local/share/check_mk/agents/` |
| `bin/` | `~/local/bin/` |
| `nagios_plugins/` | `~/local/lib/nagios/plugins/` |
| `temp/` | not in the site; scratch space at `$WORKSPACE/temp`, not tracked |

Never create symlinks in `~/local` that point to directories outside it:
since Checkmk 2.5 every config generation (`cmk -U`/`-R`, activation)
snapshots `~/local` and fails on them (`IsADirectoryError`).

### Test systems

Start them on the host with Docker in the network `checkmk-dev`: there the site
reaches them by container name, and they reach the site under the name of the
workspace folder (port 5000). All plugins share this network, so begin names
with the plugin name:

```bash
docker run -d --rm --network checkmk-dev --name <name>-target debian:12-slim sleep infinity
```

Stop and remove only containers that you started. Scripts that set up test
systems belong in `tools/`.

## Commands

```bash
.devcontainer/test-fast.sh            # pytest on the host, takes seconds
.devcontainer/test-fast.sh --types    # pyright with the Checkmk sources

.devcontainer/site .devcontainer/ci.sh       # everything CI runs (lint, tests, validate)
.devcontainer/site cmk-validate-plugins      # all plugins load?
.devcontainer/site .devcontainer/test-host.sh <host> <agent-output-file>   # host with canned agent output
.devcontainer/site cmk -vI --detect-plugins=<plugin> <host>   # discovery
.devcontainer/site cmk -v --detect-plugins=<plugin> <host>    # check
.devcontainer/site cmk -R                    # reload config after check plugin changes
.devcontainer/site omd restart apache        # after ruleset/graphing changes
```

Use `test-fast.sh` while developing and `ci.sh` before a commit: only the result
of `ci.sh` counts, and only there tests can use the site or compiled Checkmk
modules. If a package is missing on the host, add it to
`.devcontainer/requirements-fast.txt`.

## MKP packaging

Build MKPs **only on explicit request**, not after every change.

**Never use `mkp release` or `mkp disable`** — they delete the bind-mounted
source files in the workspace (denied in `.claude/settings.json` and refused by
`.devcontainer/site`).

A PostToolUse hook (`.claude/hooks/format-python.sh`) runs isort and black on
every Python file you edit; don't reformat by hand afterwards.

The manifest is the file `package` in the repo root (tracked in git).
`.devcontainer/startup.sh` links it into `~/var/check_mk/packages/<name>`.

First time (no `package` file yet):

```bash
.devcontainer/site mkp template <name>    # writes ~/tmp/check_mk/<name>.manifest.temp
.devcontainer/site bash -c 'cp ~/tmp/check_mk/<name>.manifest.temp "$WORKSPACE/package"'
# Trim ./package to this plugin's files only (it lists ALL unpackaged files of
# the site), set title/author/description/version/version.min_required
```

Each build:

```bash
# 1. bump 'version' in ./package, add new files to its 'files' dict
# 2. build and copy the .mkp into the workspace
.devcontainer/site .devcontainer/build.sh
# 3. update Changelog.md
```
