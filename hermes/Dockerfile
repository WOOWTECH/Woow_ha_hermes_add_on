# Woow Hermes Agent add-on.
#
# Built FROM the upstream image pinned by digest, plus the `slim` steps of
# Woow_podman_hermes (container/Containerfile), plus the add-on layer: nginx
# for HA Ingress, jq for the options, and the s6 services in rootfs/.
#
# The ARG is deliberately not called BUILD_FROM: the Supervisor overrides
# BUILD_FROM with its own base image when it builds a local add-on.
ARG HERMES_BASE=docker.io/nousresearch/hermes-agent:v1.1.2@sha256:9f8dd7b15c93167a77a9fc0b72eca822d1ff35c322f5cdd0381c3bb18ca3d312
FROM ${HERMES_BASE}
USER root
SHELL ["/bin/bash", "-o", "pipefail", "-c"]

# ---- vendored from Woow_podman_hermes container/Containerfile (slim) ----
ARG OFFICECLI_VERSION=v1.0.135
ARG OFFICECLI_SHA256=00028af3db48678fc9ff6c8f9e70fa4c150dcee2b43ed85254afc8f4a48e13eb
ARG SUPERPOWERS_REF=b36e0829c6d0140e93cfef2ca599b1b07d4a7797

RUN apt-get update \
 && apt-get install -y --no-install-recommends tmux nginx libnginx-mod-http-js jq \
 && rm -rf /var/lib/apt/lists/* /etc/nginx/sites-enabled /etc/nginx/conf.d \
 && ln -sf /opt/hermes/.venv/bin/hermes /usr/local/bin/hermes \
 && rm -f /usr/local/bin/argocd /usr/local/bin/helm /usr/bin/docker \
 && rm -rf /opt/hermes/skills/apple /opt/hermes/skills/gaming /opt/hermes/skills/email \
           /opt/hermes/skills/social-media /opt/hermes/skills/yuanbao /opt/hermes/skills/media/heartmula \
           /opt/hermes/skills/media/songsee /opt/hermes/skills/media/spotify \
           /opt/hermes/skills/media/youtube-content /opt/hermes/skills/smart-home/openhue

# 0.1.25: PyAV 19.1.0 (bundled FFmpeg 9.1) replaces the base's av 18.1.1 (bundled FFmpeg 8.1.3, 15
# Critical/High CVEs fixed in 9.1), pinned in deps/av.txt. uv replaces it in the venv and `uv cache clean`
# drops the copy unpacked in upstream's uv cache; the check proves one av and one libavcodec are left
# under /opt/hermes (the scanner reads both places). patches/faster-whisper-av19.py keeps local
# speech-to-text working on it. The ffmpeg/ffprobe commands (upstream's static 9.0.1) are not changed.
# 0.1.23: ddgs (the default web search since 0.1.22) and primp, its HTTP client, at the versions and
# wheels of the published 0.1.21 image, hash-checked and without dependency resolution (up to 0.1.22
# only ddgs was pinned, so a rebuild took a newer primp). What else they need comes from the base
# image; check-deps.py fails the build when any of them, or a requirement, differs from deps/.
# No uv cache: it left about 1.7 MB in /root/.cache/uv (0.1.21) that nothing reads.
COPY deps/ /tmp/woow-deps/
RUN SITE="$(/opt/hermes/.venv/bin/python3 -c 'import site; print(site.getsitepackages()[0])')" \
 && UV="$(/opt/hermes/.venv/bin/python3 -c 'from pm import uv_launcher; print(uv_launcher("uv"))')" \
 && "$UV" pip install --no-cache --no-deps --require-hashes --python /opt/hermes/.venv/bin/python3 \
      --target="$SITE" -r /tmp/woow-deps/ddgs.txt \
 && /opt/hermes/.venv/bin/python3 -I /tmp/woow-deps/check-deps.py --forbid /root/.cache/uv \
 && /opt/hermes/.venv/bin/python3 -c 'from ddgs import DDGS' \
 && "$UV" pip install --no-cache --no-deps --require-hashes --python /opt/hermes/.venv/bin/python3 -r /tmp/woow-deps/av.txt \
 && /opt/hermes/.venv/bin/python3 -I -c 'import importlib.metadata as m, av; v = [d.version for d in m.distributions() if d.metadata["Name"].lower() == "av"]; assert v == ["19.1.0"] and av.ffmpeg_version_info == "9.1", (v, av.ffmpeg_version_info)' \
 && "$UV" cache clean av --cache-dir /opt/hermes/uv-cache \
 && test "$(find /opt/hermes -name 'libavcodec*.so*' | wc -l)" = 1 \
 && rm -rf /tmp/woow-deps

RUN curl -fsSL --retry 5 -o /usr/local/bin/officecli \
      "https://github.com/iOfficeAI/OfficeCLI/releases/download/${OFFICECLI_VERSION}/officecli-linux-x64" \
 && echo "${OFFICECLI_SHA256}  /usr/local/bin/officecli" | sha256sum -c - \
 && chmod 0755 /usr/local/bin/officecli \
 && DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=true officecli --version

# v0.23.6 carries RFC 9207 issuer through the native dashboard OAuth flow.
# Keep the upstream SDK issuer validation; do not reapply the old permissive override.

# v0.23.6 replaced agent-browser with native browser_exec and bundled Chromium.
# Use the hash-checked browser already shipped by the digest-pinned image; the
# baked path survives Home Assistant replacing /opt/data with addon_config.
RUN BROWSER="$(/opt/hermes/.venv/bin/python -c 'from hermes_cli.browser_runtime import chromium_executable; p = chromium_executable(allow_override=False); assert p; print(p)')" \
 && test -x "$BROWSER" \
 && test "$(readlink -f "$BROWSER" | cut -d/ -f2-3)" != opt/data \
 && /command/s6-setuidgid hermes "$BROWSER" --version

# Own patches to upstream code. They exit 1 when an anchor is missing.
COPY patches/ /tmp/woow-own-patches/
RUN python3 /tmp/woow-own-patches/upstream-contract.py \
 && python3 /tmp/woow-own-patches/ha-restore-ownership.py \
 && python3 /tmp/woow-own-patches/ha-restore-ownership.py --check \
 && /bin/sh -n /opt/hermes/docker/stage2-hook.sh \
 && python3 /tmp/woow-own-patches/scoped-prompt-gc.py \
 && python3 /tmp/woow-own-patches/scoped-prompt-gc.py --check \
 && python3 /tmp/woow-own-patches/ha-exec-boundary.py --installed-shim /opt/hermes/bin/hermes \
 && python3 /tmp/woow-own-patches/ha-exec-boundary.py --check --installed-shim /opt/hermes/bin/hermes \
 && /opt/hermes/.venv/bin/python3 -I /tmp/woow-own-patches/faster-whisper-av19.py \
 && /opt/hermes/.venv/bin/python3 -I /tmp/woow-own-patches/faster-whisper-av19.py --check \
 && ffmpeg -hide_banner -loglevel error -f lavfi -i sine=frequency=440:duration=2 -c:a libopus /tmp/woow-stt.ogg \
 && /opt/hermes/.venv/bin/python3 -I -c 'from faster_whisper.audio import decode_audio; n = len(decode_audio("/tmp/woow-stt.ogg")); assert 31000 < n < 33000, n' \
 && rm -f /tmp/woow-stt.ogg \
 && cmp /opt/hermes/bin/hermes /opt/hermes/docker/hermes-exec-shim.sh \
 && sha256sum /opt/hermes/bin/hermes /opt/hermes/docker/hermes-exec-shim.sh \
 && /bin/sh -n /opt/hermes/bin/hermes \
 && /bin/sh -n /opt/hermes/docker/hermes-exec-shim.sh \
 && /bin/sh -n /opt/hermes/docker/main-wrapper.sh \
 && rm -rf /opt/hermes/__pycache__ \
 && find /opt/hermes/tools -type d -name __pycache__ -prune -exec rm -rf {} + \
 && rm -rf /tmp/woow-own-patches

RUN git clone --filter=blob:none https://github.com/obra/superpowers.git /tmp/sp \
 && git -C /tmp/sp checkout --quiet "${SUPERPOWERS_REF}" \
 && mkdir -p /opt/woow/seed \
 && cp -a /tmp/sp/skills /opt/woow/seed/skills \
 && rm -rf /tmp/sp

# Preserve upstream's root-owned immutable application and dependency trees.

# ---- add-on layer ----
COPY vendor/podman/fix-model-routes.py /opt/woow/fix-model-routes.py
COPY rootfs/ /
# Reviewed operator adapter: reload only the supervised Dashboard, retain the
# native privilege-drop shim and all non-Dashboard CLI behavior.
COPY --chmod=0555 vendor/paseo/dashboard_control.py vendor/paseo/profile_lifecycle.py vendor/paseo/resource_limits.py /opt/hermes-paseo-dashboard-control/
# 1.x: .venv/bin/hermes is a symlink to ../../libexec/hermes; replace the link, not its target.
RUN rm -f /opt/hermes/.venv/bin/hermes
COPY --chmod=0555 vendor/paseo/hermes /opt/hermes/.venv/bin/hermes
RUN chmod 0755 /etc/cont-init.d/00-woow-options /etc/cont-init.d/003-woow-data-owner /etc/cont-init.d/004-woow-hold-defaults \
               /etc/cont-init.d/020-woow-provision /etc/cont-init.d/035-woow-first-config \
               /etc/cont-init.d/03-woow-dotenv /etc/cont-init.d/04-woow-state-checkpoint-mark \
               /etc/cont-finish.d/99-woow-state-checkpoint /usr/local/bin/woow-provision \
               /etc/s6-overlay/s6-rc.d/woow-nginx/run /etc/s6-overlay/s6-rc.d/woow-provision/run

# S6_KILL_FINISH_MAXTIME bounds each /etc/cont-finish.d script (0.1.21: the state.db checkpoint,
# which stops itself at 3.5 s). s6-overlay 3.2.3.0 uses 0, no limit, when it is unset.
# The non-secret settings the podman unit set, minus the ones upstream no longer
# reads (HERMES_DASHBOARD_INSECURE, HERMES_DASHBOARD_TUI) and the UID-1000 remap
# (no migrated data, so the image's own UID 10000 and HERMES_TUI_DIR are kept).
ENV HERMES_GATEWAY_BOOTSTRAP_STATE=running \
    HERMES_DASHBOARD=1 \
    HERMES_DASHBOARD_HOST=0.0.0.0 \
    HERMES_DASHBOARD_PORT=9119 \
    API_SERVER_ENABLED=true \
    API_SERVER_HOST=0.0.0.0 \
    API_SERVER_CORS_ORIGINS=* \
    WEBHOOK_ENABLED=true \
    WEBHOOK_PORT=8644 \
    GATEWAY_ALLOW_ALL_USERS=true \
    HERMES_WRITE_SAFE_ROOT=/opt/data:/media \
    DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=true \
    NODE_OPTIONS=--max-old-space-size=4096 \
    S6_BEHAVIOUR_IF_STAGE2_FAILS=2 \
    S6_SERVICES_GRACETIME=25000 \
    S6_KILL_GRACETIME=25000 \
    S6_KILL_FINISH_MAXTIME=5000

# Build-time proofs. A base bump that moves a patched or rewritten anchor fails here.
RUN set -e; \
    W=/opt/hermes/hermes_cli/web_dist/assets; \
    grep -lq 'function(e){return`/`+e}' "$W"/*.js; \
    grep -lq 'href:`/config`' "$W"/*.js; \
    grep -q 'iss: Optional\[str\] = None' /opt/hermes/hermes_cli/web_routers/mcp.py; \
    nginx -V 2>&1 | grep -q -- '--with-http_sub_module'; \
    test -f /usr/lib/nginx/modules/ngx_http_js_module.so; \
    test -s /etc/hermes/chromium-executable-path; \
    /opt/hermes/.venv/bin/python -c 'import aiohttp' && /opt/hermes/.venv/bin/python -c 'import ast; ast.parse(open("/opt/woow/ws_relay.py").read())'; \
    nginx -t -c /etc/nginx/nginx.conf; \
    command -v tmux jq officecli timeout; \
    /opt/hermes/.venv/bin/python3 -I -c 'import sqlite3; assert hasattr(sqlite3.Connection, "setconfig") and sqlite3.SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE'; \
    /opt/hermes/.venv/bin/python3 -I /opt/woow/state_checkpoint.py --help >/dev/null; \
    test -x /usr/local/bin/hermes; \
    test -x /etc/cont-init.d/003-woow-data-owner && bash -n /etc/cont-init.d/003-woow-data-owner; \
    test -x /etc/cont-init.d/004-woow-hold-defaults && bash -n /etc/cont-init.d/004-woow-hold-defaults; \
    test -f /opt/hermes/cli-config.yaml.example && test -f /opt/woow/restore_ownership.py && command -v setpriv >/dev/null; \
    /opt/hermes/.venv/bin/python -I -c 'import sys; sys.path.insert(0, "/opt/hermes"); from hermes_cli.config_backend import get_config_backend, read_config_doc, write_config_key; from hermes_cli import default_plugins as dp; from hermes_cli.left_core_migration import LEFT_CORE, feature_in_use; assert callable(dp._recorded) and callable(dp._installed_dir) and {"google", "qqbot", "weixin"} <= {f.plugin for f in LEFT_CORE}'; \
    test ! -e /root/.cache/uv; \
    test -f /opt/woow/seed/skills/brainstorming/SKILL.md

ARG BUILD_VERSION=dev
ENV WOOW_IMAGE_VERSION=${BUILD_VERSION}
# Declared before FROM, so it has to be declared again to be used here.
ARG HERMES_BASE
ARG BUILD_ARCH
LABEL io.hass.name="Woow Hermes Agent" \
      io.hass.type="addon" \
      io.hass.arch="${BUILD_ARCH}" \
      io.hass.version="${BUILD_VERSION}" \
      io.woowtech.hermes.base="${HERMES_BASE}" \
      org.opencontainers.image.source="https://github.com/WOOWTECH/Woow_ha_hermes_add_on"

# 0.1.22: start-up grace for the Supervisor watchdog (config.yaml `watchdog: tcp://...:9119`).
# Without a health check the Supervisor marks the add-on "started" as soon as the container runs
# and checks 9119 every 120 s, restarting it at the second miss in a row, so a start that takes
# 120-240 s (a slow first start on a machine short of memory) can be restarted mid-way. With a
# health check the add-on stays in "startup" until Docker reports it healthy, and the TCP watchdog
# skips it until then. The probe is the same check as the watchdog's (a TCP connect to the
# Dashboard on 9119), so once started nothing changes. A start that never opens 9119 turns
# "unhealthy" after the 600 s start period plus 6 failed probes 30 s apart (13 min), and the
# Supervisor restarts an unhealthy add-on whose watchdog is on. test/test-watchdog-health.py
# checks these numbers; the candidate job checks the image's health states.
HEALTHCHECK --start-period=600s --start-interval=5s --interval=30s --timeout=10s --retries=6 \
    CMD ["/bin/bash", "-c", "exec 3<>/dev/tcp/127.0.0.1/9119"]

# Keep upstream's dispatcher (it execs s6-overlay's /init as PID 1). Under s6,
# `gateway run` registers the gateway as the supervised gateway-default service
# and this process becomes a heartbeat.
ENTRYPOINT ["/opt/hermes/docker/entrypoint-dispatch.sh"]
CMD ["gateway", "run"]
