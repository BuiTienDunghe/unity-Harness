# Leaf-Unity headless image: run the Unity-independent part of a coin-arena
# project (Assets/Scripts/Core + EditMode tests without UnityEngine) with
# dotnet + NUnit, offline. Built by scripts/coin_arena_harbor.py build-image,
# which assembles the context (runner/ = a copy of the legacy headless backend).
# Python comes from the official image of the same Debian release (bookworm), so
# the build needs no apt mirror; the runner uses the standard library only.
FROM python:3.12-slim-bookworm AS python
FROM mcr.microsoft.com/dotnet/sdk:8.0
COPY --from=python /usr/local /usr/local
RUN ldconfig && python3 --version
ENV DOTNET_CLI_TELEMETRY_OPTOUT=1 \
    DOTNET_NOLOGO=1 \
    DOTNET_SKIP_FIRST_TIME_EXPERIENCE=1 \
    LEAF_UNITY_CACHE=/opt/leaf-unity/cache \
    PYTHONDONTWRITEBYTECODE=1
COPY runner /opt/leaf-unity/runner
COPY run-unity-tests /usr/local/bin/run-unity-tests
# Restore the NuGet packages (NUnit, test SDK) at build time: tasks run with no network.
RUN chmod +x /usr/local/bin/run-unity-tests \
    && PYTHONPATH=/opt/leaf-unity/runner python3 -c \
       "from harness.backends.headless import HeadlessBackend; HeadlessBackend()._ensure_template()"
# Small models often type ./run-unity-tests from the project root (Phase 0 coin-arena
# baseline, 2026-12-02): keep a wrapper there too. The task workspace is unpacked
# into /app on top of it.
RUN mkdir -p /app \
    && printf '#!/bin/sh\nexec /usr/local/bin/run-unity-tests "$@"\n' > /app/run-unity-tests \
    && chmod +x /app/run-unity-tests
WORKDIR /app
