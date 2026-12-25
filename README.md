# Checkmk plugin development template

Devcontainer template for developing Checkmk extensions (agent-based checks,
special agents, rulesets, graphing, bakery plugins, MKPs) with a real Checkmk
site and Claude Code. Clone it once per plugin.

What you get:

- A Checkmk site `cmk` (official `checkmk/check-mk-<edition>` image), started
  on every container start, GUI login `cmkadmin`/`cmkadmin`
- Workspace directories bind-mounted into the site's `local/` hierarchy, so
  plugin changes are live without copying
- Python tooling: pytest, pytest-cov and requests-mock in the site Python
  (pytest ships with Checkmk 2.4, the image adds it for 2.5); black, isort and
  flake8 in a separate venv (configured in `pyproject.toml` / `.flake8`)
- Claude Code runs on the host, not in the container: it can start test systems
  with Docker, use a browser and rebuild the container. Site commands go through
  `.devcontainer/site` (`.devcontainer/site cmk -v myhost`). A hook formats every
  Python file Claude edits with the pinned black/isort; `mkp release` and
  `mkp disable`, which delete source files, are refused
- Checkmk's Python sources on the host, for reading and for fast checks without
  the emulated container: `.devcontainer/test-fast.sh` (pytest),
  `.devcontainer/test-fast.sh --types` (pyright)
- `.devcontainer/build.sh` to build the MKP from the `package` manifest
- `.devcontainer/test-host.sh` to create a host whose agent output comes from
  a file, for discovery/check runs against canned data
- GitHub Actions (`.github/workflows/ci.yml`): lint, pytest and
  `cmk-validate-plugins` in the devcontainer image on every push; on a tag
  `v<version>` also the MKP as a GitHub release

Requirements on the host (macOS, Linux or WSL): Docker (Desktop), Node.js (for the
Dev Containers CLI), [uv](https://docs.astral.sh/uv/), jq and Claude Code with the
[checkmk-plugin-dev skill](https://github.com/chexma/claude_code_checkmk_plugin_skill):

```bash
claude plugin marketplace add chexma/claude_code_checkmk_plugin_skill
claude plugin install checkmk-plugin-dev@chexma-checkmk
# Type errors right after each edit (enabled in .claude/settings.json)
claude plugin install pyright-lsp@claude-plugins-official
npm install -g pyright
```

`.claude/settings.json` allows routine commands without prompts (`test-fast.sh`, and
through `.devcontainer/site`: pytest, `ci.sh`, `test-host.sh`, `cmk -v`, ...). Everything
else, e.g. `docker run`, follows your own permission settings.

## Start a new plugin

```bash
git clone https://github.com/chexma/checkmk-plugin-template.git checkmk_plugin_foo
cd checkmk_plugin_foo
.devcontainer/init-plugin.sh foo <url-of-the-new-plugin-repo>
```

`init-plugin.sh` creates `CLAUDE.local.md` (see below) and `plugins/foo/`,
renames the template remote to `template` and sets `origin`
(leave out the URL to keep the remotes as they are). Then:

1. Set `EDITION` and `VARIANT` (Checkmk version) in
   `.devcontainer/devcontainer.json`.
2. Describe the plugin in `CLAUDE.local.md`, commit.
3. Build and start the container (also after a restart of Docker):
   `npx -y @devcontainers/cli@latest up --workspace-folder .`
4. `.devcontainer/selftest.sh` checks the setup.
5. Run `claude` in the plugin folder on the host and accept the trust dialog
   (once per plugin): until then Claude Code ignores the project's permissions
   and the format hook in `.claude/settings.json`.
6. `.devcontainer/site --url` prints the address of the Checkmk GUI.

VS Code: open the folder locally and let Claude run in its terminal. "Dev
Containers: Reopen in Container" works as well (same container, site Python,
debugger), but costs over 1 GB of memory; start Claude there with "Terminal: Create
New Integrated Terminal (Local)".

## Claude instructions: CLAUDE.md and CLAUDE.local.md

`CLAUDE.md` is generic (environment, commands, MKP rules), comes from the
template and is tracked. Everything about the plugin itself (purpose,
external system, architecture, conventions) goes into `CLAUDE.local.md`:
Claude Code loads it next to `CLAUDE.md`, but git ignores it, so nothing
about the plugin is exposed in the repo. It exists only on your machine, as
does Claude's memory in `~/.claude/projects/`: keep a copy if you need it
elsewhere.

## Test against canned agent output

```bash
.devcontainer/site .devcontainer/test-host.sh myhost temp/myhost.agent_output   # or a script with #!
.devcontainer/site cmk -vI --detect-plugins=<plugin> myhost
.devcontainer/site cmk -v --detect-plugins=<plugin> myhost
.devcontainer/site .devcontainer/test-host.sh --remove myhost
```

## Test against real systems

Containers in the Docker network `checkmk-dev` reach each other by name. A test
system started with `docker run --network checkmk-dev --name foo-target ...` is
`foo-target` for the site. All plugins share the network, so begin the names with
the plugin name.

## CI and releases

`.devcontainer/site .devcontainer/ci.sh` runs the same checks as CI; run it before
pushing.
To release: bump `version` in `package`, commit, then
`git tag v<version> && git push origin v<version>`. CI builds the MKP and
attaches it to a GitHub release; it fails if the tag and `version` differ.

## Migrate an existing plugin

For plugin folders from an older devcontainer setup (with or without git):
`.devcontainer/MIGRATION.md` is a step-by-step guide for Claude Code. In the
plugin folder on the host, ask Claude:

```text
Add https://github.com/chexma/checkmk-plugin-template.git as git remote
"template" (run `git init -b main` first if this is no git repo), fetch it and
follow `git show template/main:.devcontainer/MIGRATION.md`, phase 1.
```

Then rebuild the container and continue with
`Follow .devcontainer/MIGRATION.md, phase 2.`

## Get template updates into a plugin repo

```bash
git pull template main
```

Template files (`.devcontainer/`, tool configs) and plugin code don't
overlap, so this usually merges cleanly.

Containers from before Claude moved to the host must be rebuilt once
(`npx -y @devcontainers/cli@latest up --workspace-folder . --remove-existing-container`;
this deletes the site with its hosts and rules). Claude's login, history and
memory of the old containers stay in the Docker volume `checkmk-claude-config`,
which is no longer used: copy what you need from `projects/*/memory/` before you
delete it.

## Layout

| Directory | Mounted / linked to (site `cmk`) | Use |
|---|---|---|
| `plugins/` | `local/lib/python3/cmk_addons/plugins/` | New-style plugins (`<family>/agent_based`, `rulesets`, ...) |
| `lib/` | `local/lib/python3/cmk/` | Library extensions (e.g. bakery v1) |
| `plugins_legacy/` | `local/share/check_mk/` | Legacy plugin locations |
| `agents/` | `local/share/check_mk/agents/` | Agent plugins for the bakery |
| `bin/` | `local/bin/` | Scripts |
| `nagios_plugins/` | `local/lib/nagios/plugins/` | Active check executables |
| `temp/` | – | Scratch space (test data, agent output), not tracked |
| `tests/` | – | pytest |

## Notes

- The container starts the site and cleans stale PID files on **every** start; the
  log is `~/var/log/devcontainer-poststart.log` in the site.
- `post-create.sh` reduces the processes of the site to save memory (3 fetchers,
  1 checker, fewer Apache workers): `zz-devcontainer.mk` and
  `zz-devcontainer.conf` in the site.
- `.devcontainer/requirements-site.txt` is installed into the site by
  `install-site-requirements.py`: the site's `pip3` always installs with
  `--target`, which would otherwise add local copies of packages Checkmk ships
  (urllib3, requests, pytest, ...) that shadow the shipped ones. The script
  installs with `--no-deps` and adds only dependencies the Checkmk version
  lacks, at the versions in `constraints-site.txt` (pin new ones there).
  Standalone tools go into `requirements-tools.txt` (own venv).
- All tool versions are pinned; bump them deliberately and rebuild. VS Code
  is configured to use the pinned black/isort/flake8 from the image, not the
  ones bundled with its extensions.
- Rebuilds pick up a new Checkmk version from `VARIANT`. Checkmk 2.5 renamed the editions
  (images `check-mk-community`, `-pro`, `-ultimate`, `-ultimatemt`; `cloud`
  became `ultimate`), so moving to 2.5 changes `EDITION` too.
- The Checkmk images exist for `linux/amd64` only. On Apple Silicon they run
  emulated, by Rosetta or QEMU ("Use Rosetta for x86_64/amd64 emulation" in Docker
  Desktop).
- Releases are documented in `Changelog.md`; built `*.mkp` files are not
  tracked (CI attaches them to the GitHub release).
- Since Checkmk 2.5 every config generation (`cmk -U`/`-R`, activation)
  copies `~/local` into a snapshot and fails on symlinks there that point to
  directories outside it (`IsADirectoryError`). Workspace directories are
  therefore bind mounts, never symlinks. Containers created from older
  template versions had such links (`~/local/tmp`, `~/local/lib/nagios/plugins`):
  pull the template and rebuild. Until then:
  `rm ~/local/tmp ~/local/lib/nagios/plugins` (removes only the links) and
  `cmk -R`; active checks in `nagios_plugins/` are unavailable meanwhile.
- Several plugin containers can run at once: each publishes its GUI on a free
  port of 127.0.0.1.
- No CPU or memory limits are set. If Pylance (installed with the Python
  extension) gets killed on large code bases, give the Docker Desktop VM more
  memory; `--memory=...` in `runArgs` would only add a cap.
