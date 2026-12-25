ARG EDITION=ultimate
ARG VARIANT=2.5.0p15
FROM checkmk/check-mk-${EDITION}:${VARIANT}

# Create the site "cmk" at build time instead of on first container start.
RUN /docker-entrypoint.sh /bin/true

# Basic development tools
RUN apt-get update && export DEBIAN_FRONTEND=noninteractive \
 && apt-get install -y --no-install-recommends \
    less \
    git \
    man-db \
    unzip \
    gnupg2 \
    jq \
    vim \
    curl \
    ca-certificates \
 && apt-get clean && rm -rf /var/lib/apt/lists/*

# The automation helper (activation, GUI, cmk-validate-plugins) runs in uvicorn,
# which kills a worker that does not answer within 5 seconds. Emulated on a busy
# host a worker needs longer just to start: it is killed and restarted forever
# ("Child process [...] died" in ~/var/log/automation-helper/error.log). The limit
# is not configurable in Checkmk, so raise uvicorn's default. No-op for versions
# without it.
RUN find /omd/versions/*/lib/python3*/site-packages/uvicorn -maxdepth 1 \
      \( -name main.py -o -name config.py \) -exec \
      sed -i -E 's/(timeout_worker_healthcheck: int = )5,/\1120,/' {} + || true

ENV DEVCONTAINER=true
ENV EDITOR=vim
ENV VISUAL=vim

COPY --chmod=644 requirements-site.txt constraints-site.txt requirements-tools.txt \
    install-site-requirements.py /tmp/

USER cmk

# Test helpers go into the site's local/lib/python3, so pytest imports them
# next to the Checkmk code. The site's pip3 wrapper always adds --target,
# which ignores installed packages and would pull in its own copies of
# requests, urllib3, pytest, ... that shadow the ones Checkmk ships; the
# script installs with --no-deps and adds only what this Checkmk version
# lacks (e.g. pytest on 2.5).
RUN PATH="/omd/sites/cmk/bin:${PATH}" \
    OMD_ROOT="/omd/sites/cmk" \
    /omd/sites/cmk/bin/python3 /tmp/install-site-requirements.py \
    /tmp/requirements-site.txt /tmp/constraints-site.txt

# Formatters and linters get their own venv (site Python, so they parse the
# same Python version), linked into ~/.local/bin, which is on PATH everywhere.
RUN /omd/sites/cmk/bin/python3 -m venv /omd/sites/cmk/.local/share/devtools \
 && /omd/sites/cmk/.local/share/devtools/bin/pip install --no-cache-dir \
    --disable-pip-version-check -r /tmp/requirements-tools.txt \
 && mkdir -p /omd/sites/cmk/.local/bin \
 && for tool in black isort flake8; do \
      ln -s /omd/sites/cmk/.local/share/devtools/bin/$tool /omd/sites/cmk/.local/bin/$tool; \
    done

# devcontainer.json builds its PATH from ${containerEnv:PATH}, so this applies
# to the VS Code remote environment as well.
# local/lib/python3/bin holds console scripts installed into the site, e.g.
# pytest on Checkmk versions that don't ship it.
ENV PATH=/omd/sites/cmk/.local/bin:/omd/sites/cmk/local/lib/python3/bin:${PATH}

# The base image allows 'omd status' 5 s; under emulation it takes slightly
# longer, so Docker reports a running site as unhealthy.
HEALTHCHECK --interval=60s --timeout=60s CMD omd status || exit 1

ENTRYPOINT ["/bin/bash"]
