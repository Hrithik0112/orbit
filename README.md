# Orbit

Local-first AI marketing orchestration. Phase 0 foundation; campaign features begin in Phase 1. See the [PRD and phase plan](docs/Orbit-PRD.md), [implementation status](docs/implementation-status.md) and [architecture](docs/architecture.md).

## Start locally

Prerequisite: Docker Desktop with Compose running. Initial images/dependencies require internet. Fixture mode requires no model, account or paid API.

```sh
./scripts/dev.sh
```

This creates `.env` from `.env.example` if absent and builds/starts PostgreSQL, Redis, Mailpit, API, worker and web. Local credentials are development-only. Open:

- Workspace shell: http://127.0.0.1:3000
- API docs: http://127.0.0.1:8000/docs
- Health / readiness: http://127.0.0.1:8000/api/v1/health and http://127.0.0.1:8000/api/v1/ready
- Mailpit inbox: http://127.0.0.1:8025

`docker compose down` stops services and retains database data. `docker compose logs -f api worker` inspects startup. If Docker is unavailable, start Docker Desktop before running the script. No campaign emails or other actions are implemented yet. Simulation mode is mandatory.

## Native development and checks

Prerequisites: Python 3.12+, uv 0.9.18, Node.js 22+, npm. Locks pin dependency resolution. To run the API natively, configure reachable dependency URLs in your environment; Compose services use internal hostnames by default.

```sh
uv sync --frozen
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest
npm ci
npm run lint
npm run typecheck
npm run build
```

Run the web with `npm run dev`; run the API with `uv run uvicorn apps.api.main:app --reload`. The web reads `API_BASE_URL` server-side (default `http://127.0.0.1:8000`). CI checks the fixture-only code and boots the full Compose stack without model keys. [Model configuration](docs/architecture.md#model-configuration) covers host Ollama setup for later phases.
