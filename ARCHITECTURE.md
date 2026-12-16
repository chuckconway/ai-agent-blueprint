# Architecture

## Layout

```
src/app/
  api/                      # HTTP: routes, login, error responses
    main.py                 # Creates the app and registers every router
    routes/                 # One module per resource, with its schemas
    auth/                   # Login providers and JWT creation
    middleware/auth.py      # CurrentUser: checks the token on each request
    core/                   # Response wrapper, error mapping, startup safety check
  agent/                    # The AI agent
    facade.py               # The entry point: runs one turn
    prompt.py               # The system prompt
    tools/                  # What the agent can do. Modules here are found automatically
    confirmation.py         # Makes irreversible tools wait for the user's click
    interceptors.py         # Hooks that change messages or replies
    streaming.py            # Server-Sent Events
    adapters/               # Hides the agent framework (Agno) and the providers
  core/                     # Domain logic. Imports nothing from the other layers
    services/               # Use cases. They own the transactions
    repositories/           # Queries
    models/                 # SQLAlchemy models
    database/               # Engine, base classes, unit of work
    task_queue/             # enqueue() and the default job timeout
    config.py, exceptions.py, identity.py, logging.py
  worker/                   # Background jobs (SAQ)
    settings.py             # Worker entry point
    tasks/                  # Jobs, registered in ALL_TASKS
    cron.py                 # Scheduled jobs

ui/src/
  features/                 # auth, chat: components, hooks, and stores side by side
  shared/                   # UI components, API client, app-wide store

migrations/                 # Alembic
scripts/                    # Check runner, smoke test, individual checks
tests/                      # Unit tests, integration/, smoke/ (stand-in model)
k8s/                        # Kubernetes manifests
.claude/skills/             # Workflows for Claude Code
```

## Layers

```
app.api    -> app.agent -> app.core
app.worker -> app.agent -> app.core
```

| Layer | Must not import |
|-------|-----------------|
| `app.core` | `app.api`, `app.agent`, `app.worker` |
| `app.agent` | `app.api`, `app.worker` |
| `app.worker` | `app.api` |

import-linter enforces this in CI, configured in `pyproject.toml`.

## How a Chat Turn Works

```
POST /api/chat/stream  { message, conversation_id? }
  |
  v
Agent.start_turn       Transaction 1: check the owner, store the message and an
  |                    empty reply, load the recent history. Errors here are
  |                    still normal HTTP errors, because nothing was sent yet.
  v
Agent.stream           No database session is held while the model runs.
  |-- adapter          Sends the prompt, history, and tools to the provider
  |-- tools            Run as the logged-in user. Irreversible ones are stored instead
  |-- events           conversation, text_delta, tool_call_*, action_requested
  v
finish_turn            Transaction 2: store the reply. Also runs if the model fails
                       or the browser disconnects.
```

A conversation handles one turn at a time. A turn may take 5 minutes.

## How Confirmation Works

1. The model calls an `IRREVERSIBLE` tool. It gets a stand-in that stores the call in `pending_actions` and runs nothing.
2. The user sees a card with the tool's name and arguments.
3. Confirm calls `POST /api/actions/{id}/confirm`, which runs the stored call once. Cancel rejects it.
4. The model sees the outcome in the history on the next turn.

## Background Jobs

```
enqueue() -> Redis -> SAQ worker -> task
```

## Login

```
POST /api/auth/login -> AuthProvider -> JWT -> browser sends it as a Bearer token
```

Only a development login is included, and the API refuses to start with it in production. Add your own in `app/api/auth/factory.py`.

## Design Decisions

| Decision | Reason |
|----------|--------|
| Confirmation is a click, not a tool parameter | The model would fill in a parameter itself |
| Tools get the user from the login | The model can't be talked into acting as someone else |
| The browser sends one message, never the history | A client can't forge what the agent said earlier |
| The same prompt and tools in every request | Providers cache the start of a request, which makes long conversations cheaper |
| Agno behind an adapter, pinned to one version | Its streaming behavior changes between releases |
| `lazy="raise"` on relationships | Hidden queries fail in development instead of slowing down production |
| Services own transactions, repositories don't commit | One use case succeeds or fails as a whole |
| SSE instead of WebSocket | Plain HTTP is enough for one-way streaming |
| SAQ instead of Celery | Async and small, and Redis is all it needs |
| `ci-checks.json` lists the checks | The same checks run locally and in CI |
