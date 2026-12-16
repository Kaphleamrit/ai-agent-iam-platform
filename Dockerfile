FROM python:3.12.10-slim
COPY --from=ghcr.io/astral-sh/uv:0.7.8 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 PYTHONUNBUFFERED=1 PATH="/app/.venv/bin:$PATH"
COPY pyproject.toml uv.lock ./
COPY agent_iam ./agent_iam
RUN uv sync --frozen --no-dev
COPY alembic.ini ./
COPY alembic ./alembic
COPY evaluation ./evaluation
COPY scripts ./scripts
RUN useradd --uid 10001 --create-home iam && chown -R iam:iam /app
USER iam
EXPOSE 8000
CMD ["sh", "scripts/start.sh"]
