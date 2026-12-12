# ECVT as a container (M8-T11): the `ecvt` CLI, its agents and plugins, nothing else.
# Published to ghcr.io/aozan88/ecvt by .github/workflows/release.yml on a version tag.
#
#   docker run --rm -v "$PWD:/work" ghcr.io/aozan88/ecvt:<version> graph --sources ecvt.yaml
#   docker run --rm -v "$PWD:/work" ghcr.io/aozan88/ecvt:<version> pr prepare --config ecvt.yaml ...
#
# A model call needs ANTHROPIC_API_KEY (`-e ANTHROPIC_API_KEY`); without it ECVT walks ($0).
# Runs as a non-root user; /work is the mounted project.

FROM python:3.11-slim AS build
WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY ecvt ./ecvt
COPY agents ./agents
COPY plugins ./plugins
RUN pip wheel --no-cache-dir --no-deps --wheel-dir /wheels .

FROM python:3.11-slim
LABEL org.opencontainers.image.title="ecvt" \
      org.opencontainers.image.description="Which existing test scenarios a change reaches, and how they fare" \
      org.opencontainers.image.source="https://github.com/aozan88/ecvt" \
      org.opencontainers.image.licenses="MIT"
# git: `ecvt pr prepare` reads the base commit with `git show`.
RUN apt-get update \
 && apt-get install -y --no-install-recommends git \
 && rm -rf /var/lib/apt/lists/* \
 && git config --system --add safe.directory '*' \
 && useradd --create-home --uid 10001 ecvt
COPY --from=build /wheels /wheels
RUN pip install --no-cache-dir /wheels/*.whl && rm -rf /wheels
USER ecvt
WORKDIR /work
ENV PYTHONUNBUFFERED=1
ENTRYPOINT ["ecvt"]
CMD ["--help"]
