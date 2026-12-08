# syntax=docker/dockerfile:1
# One image, several roles: `docker run vor:local <migrate|api|worker|all|jobs|openapi>`; default `all`.

FROM node:24-trixie-slim AS web
WORKDIR /src
COPY clients/ts clients/ts
COPY web web
RUN npm ci --prefix clients/ts && npm --prefix clients/ts run build \
    && npm ci --prefix web && npm --prefix web run build

FROM python:3.13-slim-trixie AS py
COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /bin/uv
ENV UV_PYTHON_DOWNLOADS=0 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
WORKDIR /app
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --frozen --no-install-project --no-dev --no-editable
COPY pyproject.toml uv.lock ./
COPY src src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-editable

FROM python:3.13-slim-trixie
RUN useradd --system --uid 10001 --home-dir /app --shell /usr/sbin/nologin vor
COPY --from=py /app/.venv /app/.venv
COPY --from=web /src/web/build /app/web
ENV PATH=/app/.venv/bin:$PATH VOR_WEB_DIR=/app/web VOR_HTTP_HOST=0.0.0.0 PYTHONUNBUFFERED=1
USER 10001
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s \
    CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/v1/health', timeout=3)"]
ENTRYPOINT ["vor"]
CMD ["all"]
