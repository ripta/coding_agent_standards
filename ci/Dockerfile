# Toolchain for `make ci` on Cloud Build. Pin each tool to the version local checks run with, and bump them together.
FROM node:26-trixie

COPY --from=ghcr.io/astral-sh/uv:0.11.6 /uv /uvx /usr/local/bin/
COPY --from=docker.io/oven/bun:1.4.2 /usr/local/bin/bun /usr/local/bin/

ARG RUMDL_VERSION=0.3.1
ARG VALE_VERSION=3.15.2
ARG CLAUDE_CODE_VERSION=2.1.334
ARG PANDOC_VERSION=3.8.2.1

ENV UV_TOOL_BIN_DIR=/usr/local/bin

# The hooks parse their input with jq. The statusline records quota history with the sqlite3 CLI.
RUN apt-get update && apt-get install -y --no-install-recommends jq sqlite3

# test-python-floor runs under 3.9. Installing it here saves a download on every build.
RUN uv python install 3.9

RUN uv tool install "rumdl==${RUMDL_VERSION}"

RUN curl -fsSL "https://github.com/errata-ai/vale/releases/download/v${VALE_VERSION}/vale_${VALE_VERSION}_Linux_64-bit.tar.gz" \
      | tar -xz -C /usr/local/bin vale

# The mediawiki2md end-to-end test runs pandoc, and fails rather than skips when it is missing.
RUN curl -fsSL "https://github.com/jgm/pandoc/releases/download/${PANDOC_VERSION}/pandoc-${PANDOC_VERSION}-linux-amd64.tar.gz" \
      | tar -xz -C /usr/local/bin --strip-components=2 "pandoc-${PANDOC_VERSION}/bin/pandoc"

RUN npm install -g "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}"
