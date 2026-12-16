---
name: local-development
description: Run the API, worker, and UI on this machine, or find out why they won't start. Use when starting local development or debugging a local setup.
---

# Local Development

## Run everything

```bash
cp env.example .env   # once, then add the API key for your LLM_PROVIDER
docker compose up
```

Open http://localhost:5173 and log in with `dev@example.com` / `dev`.

| Service | Address | After a change |
|---------|---------|----------------|
| UI | localhost:5173 | Reloads by itself |
| API | localhost:8000, docs at `/docs` | Reloads by itself |
| Worker | none | `docker compose restart worker` |
| PostgreSQL | localhost:5432 | |
| Redis | localhost:6379 | |

After changing Python dependencies or a migration, run `docker compose up --build`.

## Run one part outside Docker

```bash
uv sync
docker compose up -d postgres redis
uv run alembic upgrade head

uv run uvicorn app.api.main:app --reload   # API
uv run saq app.worker.settings.settings    # worker
cd ui && npm install && npm run dev        # UI
```

The UI sends `/api` to `http://localhost:8000`. Set `API_PROXY_TARGET` to use another address.

`DEBUG=true` in `.env` logs every SQL statement.

## When something is wrong

| Symptom | Cause |
|---------|-------|
| "Refusing to start" in the API log | `.env` needs `ENVIRONMENT=development` |
| "Address already in use" | `lsof -i :8000` shows what has the port |
| Replies fail, everything else works | The API key or `LLM_PROVIDER` in `.env` |
| "relation does not exist" | Migrations didn't run: `docker compose logs migrations` |
| A job never runs | It isn't in `ALL_TASKS`, or the worker needs a restart |

For anything else, start with `docker compose ps` and `docker compose logs <service>`.
