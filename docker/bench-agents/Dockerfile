# bench-agents: the task image of bench-v9-30 plus the two outside harnesses, at fixed versions.
FROM node:24-bookworm-slim AS node
FROM leaf-unity-headless:3
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && npm install -g --no-fund --no-audit @earendil-works/pi-coding-agent@1.12.0 @anthropic-ai/claude-code@2.1.358 \
 && pi --version && claude --version
RUN useradd -m -u 1000 agent
