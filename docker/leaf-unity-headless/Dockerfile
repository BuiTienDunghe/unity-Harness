# Leaf-Unity headless image: run the Unity-independent part of a coin-arena
# project (Assets/Scripts/Core + EditMode tests without UnityEngine) with
# dotnet + NUnit, offline. Built by scripts/coin_arena_harbor.py build-image,
# which assembles the context (runner/ = a copy of the legacy headless backend).
# Python comes from the official image of the same Debian release (bookworm), so
# the build needs no apt mirror; the runner uses the standard library only.
#
# The agent gets `run-unity-tests` but not the runner's source: at 128k context
# agents read /opt/leaf-unity/runner and imported its Unity YAML code as a tool
# (coin-arena 128k ablation, 2026-12-02), which a "Leaf without Unity tooling"
# baseline must not offer. The runner ships as a sourceless bytecode zipapp. The
# agent runs as root, so this hides the code rather than locking it away; the
# verifier never uses it (it brings its own copy in /tests).
FROM python:3.12-slim-bookworm AS python
FROM mcr.microsoft.com/dotnet/sdk:8.0
COPY --from=python /usr/local /usr/local
RUN ldconfig && python3 --version
ENV DOTNET_CLI_TELEMETRY_OPTOUT=1 \
    DOTNET_NOLOGO=1 \
    DOTNET_SKIP_FIRST_TIME_EXPERIENCE=1 \
    LEAF_UNITY_CACHE=/usr/lib/leaf-unity/cache \
    PYTHONDONTWRITEBYTECODE=1
COPY runner /tmp/rut
COPY run-unity-tests /tmp/rut/__main__.py
# Restore the NuGet packages (NUnit, test SDK) at build time: tasks run with no
# network. Then compile the runner to legacy .pyc, drop every .py and zip it.
RUN mkdir -p /usr/lib/leaf-unity \
    && cp /tmp/rut/harness/backends/headless_shim/HeadlessTestConfig.cs /usr/lib/leaf-unity/ \
    && PYTHONPATH=/tmp/rut python3 -c \
       "from harness.backends.headless import HeadlessBackend; HeadlessBackend()._ensure_template()" \
    && python3 -m compileall -b -q /tmp/rut \
    && find /tmp/rut -name '*.py' -delete \
    && find /tmp/rut -name '__pycache__' -prune -exec rm -rf {} + \
    && rm -rf /tmp/rut/harness/backends/headless_shim \
    && cd /tmp/rut && python3 -m zipfile -c /usr/lib/leaf-unity/rut.pyz . \
    && rm -rf /tmp/rut \
    && printf '#!/bin/sh\nexec python3 /usr/lib/leaf-unity/rut.pyz "$@"\n' > /usr/local/bin/run-unity-tests \
    && chmod +x /usr/local/bin/run-unity-tests
# Small models often type ./run-unity-tests from the project root (Phase 0 coin-arena
# baseline, 2026-12-02): keep a wrapper there too. The task workspace is unpacked
# into /app on top of it.
RUN mkdir -p /app \
    && printf '#!/bin/sh\nexec /usr/local/bin/run-unity-tests "$@"\n' > /app/run-unity-tests \
    && chmod +x /app/run-unity-tests
WORKDIR /app
