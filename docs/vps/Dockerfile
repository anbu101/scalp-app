# VPS_MODE_DOC_20261129 — reference recipe for running Scalp Terminal on Linux (see docs/VPS_MODE.md).
# Tested 29 Nov 2026: Ubuntu 24.04 x86_64, Python 3.10, clean git HEAD; boots in ~15 s, UI loads.
# Build context = a folder holding src/backend and src/frontend from `git archive HEAD backend frontend`:
#   mkdir -p /tmp/vps-ctx/src && git archive HEAD backend frontend | tar -x -C /tmp/vps-ctx/src
#   docker build -t scalp-vps-test -f docs/vps/Dockerfile /tmp/vps-ctx
# The two *_SERVER/URL variables below point at a dead address ON PURPOSE, so a test container never
# reaches the real licence server or Fleet Monitor. Remove them only on a real VPS that Anbu has added.
# SCALP_HOST=0.0.0.0 is for the container's port mapping; on a real VPS bind to the Tailscale IP.
FROM --platform=linux/amd64 node:22-bookworm-slim AS ui
WORKDIR /src/frontend
COPY src/frontend/package.json src/frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY src/frontend/ ./
RUN CI=false npm run build

FROM --platform=linux/amd64 ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
      software-properties-common curl ca-certificates sqlite3 tzdata \
 && add-apt-repository -y ppa:deadsnakes/ppa && apt-get update \
 && apt-get install -y --no-install-recommends python3.10 python3.10-venv python3.10-dev build-essential \
 && rm -rf /var/lib/apt/lists/*
RUN useradd -m scalp
USER scalp
WORKDIR /home/scalp/app
COPY --chown=scalp src/backend/requirements.txt backend/requirements.txt
RUN python3.10 -m venv /home/scalp/venv && /home/scalp/venv/bin/pip install -q --upgrade pip \
 && /home/scalp/venv/bin/pip install -q -r backend/requirements.txt
COPY --chown=scalp src/backend/ backend/
COPY --chown=scalp --from=ui /src/frontend/build frontend/build
ENV TZ=Asia/Kolkata \
    SCALP_HOST=0.0.0.0 SCALP_PORT=47321 \
    SCALP_LICENSE_SERVER=http://127.0.0.1:9 \
    SCALP_MONITOR_URL=http://127.0.0.1:9
EXPOSE 47321
CMD ["/home/scalp/venv/bin/python", "backend/main.py"]
