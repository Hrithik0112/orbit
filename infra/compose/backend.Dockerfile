FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir uv==0.9.18
COPY pyproject.toml uv.lock alembic.ini ./
COPY backend ./backend
COPY apps/api ./apps/api
RUN uv sync --frozen --no-dev
ENV PATH="/app/.venv/bin:$PATH"
RUN useradd --create-home orbit && install -d -o orbit -g orbit /home/orbit/asset-exports
USER orbit
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn apps.api.main:app --host 0.0.0.0 --port 8000"]
