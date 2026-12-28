# Builds Tadam, the demo company, with the same steps as its own Dockerfile. Nothing of Tadam is in this repository:
# `company` is its repository at one fixed commit, see docker-compose.yml. (Compose on Windows cannot build straight from an address, so this file is needed.)
FROM node:24-slim AS web
WORKDIR /web
COPY --from=company web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY --from=company web/ ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
COPY --from=company pyproject.toml uv.lock ./
RUN pip install --no-cache-dir uv && uv sync --frozen --no-dev
COPY --from=company backend/ backend/
COPY --from=company worker/ worker/
COPY --from=web /web/dist web/dist
RUN useradd --system tadam
USER tadam
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
CMD ["sh", "-c", "python -m backend.setup && exec python -m backend.main"]
