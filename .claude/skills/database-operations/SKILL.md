---
name: database-operations
description: Connect to PostgreSQL, look at tables and data, and create, apply, or undo Alembic migrations. Use when debugging data or changing the schema.
---

# Database Operations

## Connect

```bash
docker compose exec postgres psql -U app -d app
```

From this machine: `postgresql://app:app@localhost:5432/app`.

`\dt` lists the tables, and `\d messages` shows one with its indexes and foreign keys.

| Table | Contains |
|-------|----------|
| `users` | Accounts |
| `conversations` | One row per chat, owned by a user |
| `messages` | Messages by position: even ones are the user's, odd ones the agent's |
| `pending_actions` | Irreversible tool calls and what the user decided |

```sql
-- The latest conversation, in order
SELECT position, role, status, left(content, 80) FROM messages
WHERE conversation_id = (SELECT id FROM conversations ORDER BY updated_at DESC LIMIT 1)
ORDER BY position;
```

## Migrations

```bash
uv run alembic current                                        # where the database is
uv run alembic revision --autogenerate -m "add phone to users"
uv run alembic upgrade head
uv run alembic downgrade -1                                   # undo the last one
uv run alembic check                                          # do the models and database match?
```

- **Read what autogenerate wrote.** It turns a rename into a drop and an add, which loses the data.
- **Follow expand/contract**, described in `CLAUDE.md`.
- **Test both directions**: upgrade, downgrade, upgrade.
- If CI reports several heads, two branches added a migration: `uv run alembic merge heads -m "merge heads"`.

## Safety

- Only read from a production database, unless the user approved the exact statement.
- Before an `UPDATE` or `DELETE`, run its `WHERE` as a `SELECT count(*)`. Then run it inside `BEGIN`, check the row count, and `COMMIT` or `ROLLBACK`.
- `alembic downgrade` drops tables and columns along with their data.
