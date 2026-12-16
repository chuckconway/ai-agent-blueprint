# AI Agent Blueprint

Rules for working in this codebase. [`ARCHITECTURE.md`](ARCHITECTURE.md) shows how the parts fit together. [`docs/SYSTEM_OVERVIEW.md`](docs/SYSTEM_OVERVIEW.md) covers deployment and outside services.

This file is loaded into every session, so keep it short and true. When you change something it describes, change it here in the same PR.

## Project Description

This is a starter blueprint for AI agent web applications: a chat agent with tools, streaming replies, stored conversations, and background jobs.

Replace this section with a description of your application when you start building.

## Honest Opposition (Required)

**If the user's approach has a significant downside, say so, even if they seem committed.** Agreeing because it's easier is a failure mode.

- State disagreements directly: "I disagree because X", not "Great idea! One small thing..."
- When you have a recommendation, say it in one line and proceed. Stop and ask only before something destructive or hard to undo, or when you truly have no recommendation.
- Never drop scope or change approach silently. If you're blocked, say what blocked you and what you're doing instead.
- When the user is right, say why the alternatives are worse.

## Branch Isolation (Required)

**Create a git worktree before changing any file.** Reading in the main checkout is fine; editing is not. This lets several agents work at once.

```bash
git fetch origin dev
git worktree add --no-track ../<project>-<type>-<short-description> -b <type>/<short-description> origin/dev
# after the PR is merged
git worktree remove ../<project>-<type>-<short-description>
```

- **Branch from `dev`, and target `dev` with every PR.** `main` is for production releases only.
- **One task, one worktree, one PR.** A task is what one PR title describes, including its tests and lint fixes. Unrelated changes get their own.
- **Don't add follow-up work to an existing PR.** Open a new one. The only commits to add are fixes that PR needs to pass CI.
- **When the user reports a bug, assume the PR is merged** and start a new worktree.

## Architecture

Layers are enforced by import-linter: `app.api` -> `app.agent` -> `app.core`, and `app.worker` -> `app.agent` or `app.core`. Nothing imports upward.

- Put domain logic in `app.core`, independent of FastAPI and Agno.
- Prefer composition over inheritance. Add a factory or strategy when behavior actually varies, not before.

### Services and Transactions

Services in `app.core.services` own the transaction. Repositories receive the session and call `flush()`, never `commit()`.

```python
async with AsyncUnitOfWork() as uow:  # commits on success, rolls back on an exception
    await ConversationRepository(uow.session).create(conversation)
```

Each aggregate root has a repository in `app.core.repositories` that extends `BaseRepository[Model]` and sets `model_class`. Put its queries there.

**Check ownership in the query**, as `ConversationRepository.get_owned` does. Another user's record is reported as not found.

### Models

Models live in `app.core.models`. Import new ones in its `__init__.py`, or Alembic won't see them.

**Never lazy-load.** Set `lazy="raise"` on every relationship and load it with `selectinload()` or `joinedload()` where it's needed.

### Errors

Raise domain exceptions from `app.core.exceptions`. The API turns them into HTTP responses (`app.api.core.exceptions`). A new exception type needs a handler there, or it becomes a 500.

### API Routes

- Each resource has a module in `app/api/routes/`, included with its prefix in `app/api/main.py`.
- Use `/` for the root path, never an empty string.
- Wrap JSON responses in `ApiResponse[T]`. Request and response schemas sit next to their routes.
- A route that needs a login takes `user: CurrentUser`.

## Agent Layer

- **Facade**: `app.agent.facade` is the only entry point for agent turns
- **System prompt**: `app.agent.prompt`, the same text for every request (see Prompt Caching)
- **Tools**: `app.agent.tools/`
- **Confirmation**: `app.agent.confirmation` makes irreversible tools wait for the user
- **Interceptors**: `app.agent.interceptors` changes messages before the model sees them, or replies before the user does. A response interceptor turns off word-by-word streaming, because it needs the whole reply
- **Adapters**: `app.agent.adapters/` hides the agent framework. Agno is imported only there
- **Streaming**: `app.agent.streaming` sends events to the browser with SSE

### Tool Registration

Add a module to `src/app/agent/tools/`. It is found automatically; there is nothing to register by hand.

```python
from app.agent.tools.registry import ToolEffect, tool
from app.core.identity import UserId

@tool("search_documents", "Search the user's documents by keyword", effect=ToolEffect.READ)
async def search_documents(user_id: UserId, query: str, limit: int = 10) -> list[dict]:
    """Search documents matching the query.

    Args:
        query: Words to look for.
        limit: Most results to return.
    """
    ...
```

- The model sees the parameter types and the `Args:` descriptions, so write both for the model.
- **A tool that touches a user's data takes `user_id: UserId`.** The app fills it in from the login, and the model can neither see nor set it. Any other type for `user_id` is refused, because the model would choose the user.
- **`effect` decides whether the tool may run unasked.** Anything that can't be undone or that leaves the system (a hard delete, a sent message, a payment) is `IRREVERSIBLE`.
- **An `IRREVERSIBLE` tool runs only when the user clicks Confirm** (`app.agent.confirmation`). The model gets a stand-in that stores the call in `pending_actions` and shows a card. Never call such a tool from other code, and never add a `confirm` parameter: the model would fill it in itself.
- The card shows the tool's name and every argument, so use names and values a user can recognize. "delete_invoice, invoice 1042" can be judged; a bare UUID can't.
- In an `IRREVERSIBLE` tool, raise a domain exception only if nothing happened. Any other exception, or taking over 60 seconds, is shown as "may or may not have happened".
- Raise a domain exception for a problem the model should explain to the user. Any other exception is logged, and the model only hears that the tool failed.

### Prompt Caching

Providers cache a request from its start, in the order tools, system prompt, messages. Rereading the cached part costs a fraction of the price, but one changed character makes everything after it full price again. Nothing fails when that happens; it only gets slower and more expensive.

- **Never put anything that changes in the system prompt, a tool's description, or an earlier message**: no date, user name, or ID. Let the model get it from a tool, such as `get_current_time`.
- **Give every request the same tools in the same order.** Don't add or remove tools per user or per message.
- **History is dropped in blocks** (`HISTORY_BLOCK`), because dropping a little on every turn would change the start of every request.
- **Check the `llm_usage` log line after changing any of this.** In a conversation's second message, `cache_read_tokens` should cover the first one. Short prompts are never cached: the minimum is 512 to 4,096 tokens, depending on the model.

### Conversations

`app.core.services.conversations` stores every turn. Use it instead of writing messages directly.

- **A turn is two transactions with the model call between them**: `start_turn`, then `finish_turn`. Never hold a database session while the model runs.
- **Check the request before streaming starts.** An error raised inside a stream can't change the HTTP status, so anything that should be a 404 or 409 belongs in `start_turn`.
- **The client never sends history**, only a conversation ID and one message.
- **History tells the model which tools it called**, in a note from the app. Without it, the model tells the user it guessed ([lesson](docs/lessons-learned/model-denied-its-own-tool-calls.md)).

## Background Jobs

Jobs run on SAQ with Redis.

1. Write the task in `src/app/worker/tasks/<module>.py`
2. Add it to `ALL_TASKS` in `src/app/worker/tasks/__init__.py`
3. Enqueue it with an explicit timeout. SAQ's own default is 10 seconds, too short for most work

```python
from app.core.task_queue.config import DEFAULT_JOB_TIMEOUT
from app.core.task_queue.interface import enqueue

await enqueue("task_name", timeout=DEFAULT_JOB_TIMEOUT, name="value")
```

Scheduled jobs go in `src/app/worker/cron.py`.

## Frontend

React 19, TypeScript, Vite, Zustand, React Router 7, and Tailwind CSS 4, in `ui/`.

- **Features** live in `ui/src/features/<name>/`, with their components, hooks, and stores side by side. Shared code is in `ui/src/shared/`.
- **Imports** use `@/`, `@features/`, and `@shared/`.
- **All API calls go through `@shared/services/api`**: `api.get`, `api.post`, or `api.stream` for SSE. CI rejects a bare `fetch()`. An error response throws `ApiError` with a `status`; a lost connection throws a plain error.
- **No browser dialogs** (`window.alert`, `confirm`, `prompt`). CI rejects them.
- **State**: `useAppStore` for app-wide state, `use<Feature>Store` for a feature, and `useState` for the rest.

## Code Quality

- **Functions**: aim for 20 lines or fewer. CI fails above a cyclomatic complexity of 10.
- **Files**: aim for 200-300 lines. CI fails above 500 (Python files don't count blank and comment lines). Split when a file has several responsibilities, not to hit a number.
- **Types and docstrings** on everything public. Say what it does and why it exists.
- **Comments** only for what the code can't say: a reason, a trap, a limit.
- **Validate input at the boundary**, and name your constants.

**Fix lint and type errors instead of suppressing them.** `# noqa` is for the rare case where the rule is wrong for that line, and it needs the rule and a reason: `# noqa: BLE001 - outermost API boundary, the client must be told`. CI counts suppressions in `src/` (`.noqa-threshold`, `.type-ignore-threshold`), and the numbers only go down.

## Database Migrations

```bash
uv run alembic revision --autogenerate -m "add phone to users"  # then read what it generated
uv run alembic upgrade head
```

**The old code must be able to run on the new schema**, because both run during a deploy. Split breaking changes over two releases:

1. **Expand**: add tables, indexes, and columns. A new column is nullable or has a `server_default`.
2. **Contract**, after the new code is deployed: backfill, add constraints, drop what's unused.

Renaming a column or changing its type means adding a new one and moving over.

## Checks and Tests

```bash
uv run python scripts/ci_check_local.py          # every check, about 30 seconds
uv run python scripts/ci_check_local.py --fix    # fix formatting and lint first
uv run python scripts/ci_check_local.py --check "Unit tests" Mypy
uv run python scripts/ci_check_local.py --list
python3 scripts/smoke_test.py                    # needs Docker and .env
```

- **`ci-checks.json` lists the checks that run both on your machine and in CI.** Add new checks there, never in a workflow file.
- **The smoke test** builds the image, starts everything with a stand-in for the model, and runs the integration tests. CI also runs it, plus a secret scan.
- **Run the smoke test yourself** after changing Docker, migrations, queries, or the worker.

When writing tests:

- Mark each one `@pytest.mark.unit` or `@pytest.mark.integration`. Integration tests live in `tests/integration/` and need a database.
- Arrange, act, assert, with a name that states the behavior.
- Every bug fix gets a test that fails without the fix.
- Mock outside services. Don't test what the type checker already guarantees.

## How to Work

- **Build a thin slice first.** Wire one path through every layer and see it work, then widen it.
- **Check the running app before saying it's done.** Passing tests are not enough.
- **Learn from bugs.** Search `docs/lessons-learned/` before you start. After a bug whose cause was surprising, add a lesson using its [template](docs/lessons-learned/TEMPLATE.md). If the same mistake happens twice, add a rule here.

## Committing

**Use the `/commit` skill.** It runs the checks, commits, pushes, and opens a PR to `dev`. Commits follow Conventional Commits: `feat:`, `fix:`, `docs:`, `refactor:`, `test:`, `chore:`.

## Configuration and Security

`env.example` lists the settings. Copy it to `.env`. Settings are defined in `app.core.config`.

- `ENVIRONMENT` defaults to `production`, where `app.api.core.safety` refuses to start the API with a published login or a weak secret. Add any new setting that is only safe locally to that check.
- Never commit secrets. CI scans the whole history.
- Use query parameters, never string-built SQL.
- Log IDs, not message contents or keys.

## Skills

| Skill | Use it to |
|-------|-----------|
| [commit](.claude/skills/commit/SKILL.md) | Check, commit, push, and open a PR (`/commit`) |
| [local-development](.claude/skills/local-development/SKILL.md) | Run the app, or find out why it won't start |
| [database-operations](.claude/skills/database-operations/SKILL.md) | Look at data, or work with migrations |

The [Superpowers](https://github.com/obra/superpowers) plugin adds general workflows such as test-driven development and debugging. It's optional, and with current models it's unclear whether it still helps:

```bash
claude plugins install superpowers@claude-plugins-official
```
