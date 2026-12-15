# A real agent: tools, history, confirmation, caching

## Original intent

> "Make the agent real: tools, history, confirmation and caching."

Why: the blueprint promises "an AI agent that does things (not just chats)". Today tools never reach the model, the model sees only the latest message, nothing is stored, and `requires_approval` is ignored.

## Non-goals

- Retrieval, long-term memory, MCP servers, multi-agent runs
- Tracing and evals
- Conversation search, rename, or sharing
- Summarizing long conversations (history is cut at a fixed number of messages)
- A second agent framework

## Design

Four PRs, each usable on its own.

### 1. Tools run

- `app/agent/tools/` becomes a package. Every module in it is imported at startup, so adding a tool is one file with one decorated function.
- `@tool(name, description, effect=...)` requires an effect: `READ`, `REVERSIBLE`, or `IRREVERSIBLE`. There is no default, so a tool can't be added without someone deciding.
- Agno builds the JSON schema from the function's types and docstring. Our own schema builder goes: it turned every list and optional into a string.
- Tools run through our wrapper, not directly. Agno sends a raw exception message to the model, which can leak secrets. The wrapper logs the real error and gives the model a safe message. Domain errors pass through, because their messages are written to be shown.
- The stream reports `tool_call_started` and `tool_call_completed`, each with an ID, so two calls to one tool stay separate.
- `IRREVERSIBLE` tools are withheld from the model until PR 3 can ask for confirmation.

### 2. Conversations are stored

- Tables: `conversations` (owner, title) and `messages` (conversation, role, content, tool calls).
- The server owns history. The client sends a conversation ID and one message, never past messages, so it can't forge them.
- Queries are scoped to the owner. Another user's conversation is a 404.
- The user's message is saved before the model runs. The reply is saved when the stream ends. If the stream fails or the client disconnects, the partial reply is saved and marked incomplete.
- The UI gets a conversation list and restores the open conversation on reload.
- Response interceptors run on streamed replies too. Today they are silently skipped.

### 3. Irreversible tools ask first

- Calling one stores a `pending_actions` row and shows a card. Nothing runs in the model's turn.
- Confirming claims the row, runs the tool, and records the result in separate transactions, so a double click or retry can't run it twice. A crash midway leaves the action "unknown", never retried automatically.
- Actions expire, belong to one user, and run with exactly the arguments shown on the card.
- We store pending actions ourselves instead of using Agno's pause and resume. It keeps approval independent of the framework and survives restarts and deploys.

### 4. Prompt and caching

- A system prompt in its own file. There is none today.
- Stable content first: tools in a fixed order, then the system prompt, then history. Anything that changes per turn, such as the date, goes last.
- Cache the tools, the system prompt, and the conversation so far. Log cache reads so a broken cache is visible.

## Risks

- A fixed history limit drops old messages without telling the user.
- Agno is pinned and these PRs rely on its event types. `tests/test_agno_adapter.py` and the smoke test cover an upgrade.

## Acceptance criteria

1. Asking something that needs a tool runs the tool, and the reply uses its result.
2. A tool that throws doesn't end the reply, and its exception text reaches neither the model nor the client.
3. An `IRREVERSIBLE` tool never runs without a confirmation.
4. A follow-up question is answered using earlier messages, including after a page reload.
5. One user can't read or add to another user's conversation.
6. Confirming twice runs the action once.
7. The second message in a conversation reads from the prompt cache.

## Validation

1. **unit** and the smoke test
2. **unit**
3. **unit** (PR 1: withheld; PR 3: staged)
4. the smoke test; **manual**: ask a follow-up, reload, ask another
5. **integration**, against a real database
6. **integration**, with concurrent confirms
7. **manual**: send two messages with a real key, then check the logged cache reads
