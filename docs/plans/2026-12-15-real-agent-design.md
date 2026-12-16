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

**Data**

- `conversations`: owner and title. The title is the start of the first message.
- `messages`: conversation, position, role, content, tool calls, status. Status is `running`, `complete`, or `incomplete`.
- A tool call is stored as an ID, name, and status, for display. Its arguments and results are not stored.

**A turn**

1. Request interceptors run, then one transaction locks the conversation, checks its owner, and adds the user's message and an empty `running` reply. The stored message is the intercepted one, so later turns can't bypass an interceptor.
2. The model runs with no database connection held.
3. A second transaction saves the reply. It runs in its own task, so a disconnect can't cancel it. If the reply failed, timed out, or was cut off, the partial text is saved as `incomplete`.

- Step 1 happens before the response starts, so errors get real status codes. Another user's conversation is a 404, the same as one that doesn't exist.
- A conversation runs one turn at a time. Sending while a reply is running is a 409.
- A turn is limited to 5 minutes. A reply still `running` after 6 was orphaned by a crash and counts as `incomplete`, so it can't block the conversation.
- The streaming and non-streaming endpoints share this path.

**History**

- The server owns it. The client sends a conversation ID and one message, never past messages, so it can't forge them. With no ID, the server creates a conversation and sends its ID as the first event.
- The model sees the last 41 to 60 messages (see 4) as text, starting from a user message. Partial replies are included and empty ones are skipped.
- The model sees which tools each past reply called and how they ended, but not their arguments or results. It can call a tool again if it needs the details. (Originally nothing was replayed, and a real model then told users it had guessed.)

**Interceptors**

- Response interceptors need the whole reply, so registering one holds the text back and sends it in one piece. If the turn fails, the unprocessed text is neither sent nor stored.

**UI**

- Each conversation has its own URL, so a reload restores it. A sidebar lists the latest 100, with a "New chat" button.
- Leaving a conversation doesn't stop its reply.

### 3. Irreversible tools ask first

- Calling one stores a `pending_actions` row and shows a card. Nothing runs in the model's turn.
- Confirming claims the row with a single update that checks the owner, the `pending` status, and the expiry. Only one request can win, so a double click or retry can't run it twice. The tool then runs, and a separate transaction records the result.
- A claim with no result after the tool timeout is shown as "unknown". It is never retried automatically.
- The action runs with exactly the arguments shown on the card. If a deploy removed the tool or changed its parameters so they no longer fit, the action fails and the user is told to ask again.
- The model sees each action's current state and result right after the reply that asked for it, so later turns know whether it was confirmed, cancelled, or failed. This is read from the action itself. Storing the outcome as a message, as first planned, would put it after a reply that is still running and break the one-turn-at-a-time check. Cards are restored on reload.
- If the same action is already waiting in the conversation, its card moves to the newest reply instead of a second one appearing. Models ask again when the user types "yes", and two cards would let the action run twice.
- A failure counts as certain only if the tool raised a domain exception. Anything else is "unknown", because a timeout or lost connection doesn't prove that nothing happened.
- Actions expire after 24 hours.
- We store pending actions ourselves instead of using Agno's pause and resume. It keeps approval independent of the framework and survives restarts and deploys.

### 4. Prompt and caching

- A system prompt in its own file. It asks for plain text, because the chat doesn't render Markdown.
- Nothing in a request changes per turn. There is no date in the prompt: even at the end of the newest message it would be gone from the next request, so the cached conversation would never match. The model calls `get_current_time` instead.
- With Anthropic, the system prompt is marked for caching, which covers the tools before it, and automatic caching follows the end of the conversation. OpenAI and Google cache by themselves. Each turn logs `llm_usage` with cache reads, so a broken cache is visible.
- The model sees the last 41 to 60 messages. Old ones are dropped 20 at a time, because each drop changes the start of the request and costs one cache miss.
- Deciding on an action after further messages changes its earlier note and also costs one miss. The model seeing the true state matters more.

## Risks

- A fixed history limit drops old messages without telling the user.
- Tool results aren't replayed, so a follow-up may call the same tool again.
- Agno is pinned and these PRs rely on its event types. `tests/test_agno_adapter.py` and the smoke test cover an upgrade.

## Acceptance criteria

1. Asking something that needs a tool runs the tool, and the reply uses its result.
2. A tool that throws doesn't end the reply, and its exception text reaches neither the model nor the client.
3. An `IRREVERSIBLE` tool never runs without a confirmation.
4. A follow-up question is answered using earlier messages, including after a page reload.
5. One user can't read or add to another user's conversation.
6. Confirming twice runs the action once.
7. With an Anthropic model and a prompt above its minimum cacheable size, the second message in a conversation reads from the cache.
8. A reply cut off by a disconnect is saved as incomplete, and the conversation can continue.
9. Two messages sent to one conversation at once can't interleave.

## Validation

1. **unit** and the smoke test
2. **unit**
3. **unit** (PR 1: withheld; PR 3: staged)
4. the smoke test; **manual**: ask a follow-up, reload, ask another
5. **integration**, against a real database
6. **integration**, with concurrent confirms
7. **manual**: send two messages with a real key, then check the logged cache reads
8. the smoke test
9. **integration**

## Review log

Codex, 2026-12-15, one round.

- P1 | 2 | Define stored tool data and replay — ACCEPT
- P1 | 2 | Define turn ordering and concurrent sends — ACCEPT
- P1 | 2 | Define transaction and cancellation boundaries — ACCEPT
- P1 | 2 | Whole-response interceptors can't change streamed text — ACCEPT
- P1 | 2 | Check ownership before headers are sent — ACCEPT
- P2 | 2 | Define creation and how the ID reaches the client — ACCEPT
- P2 | 2 | Specify the history limit and incomplete turns — ACCEPT
- P2 | 2 | Deduplicate retried requests — REJECT: no client retries automatically; a manual resend is a new message
- P2 | 2 | Cover the non-streaming endpoint — ACCEPT
- P1 | 3 | Attach action results to history and survive reload — ACCEPT
- P1 | 3 | Specify atomic claim checks — ACCEPT
- P2 | 3 | Define recovery of abandoned claims — ACCEPT
- P2 | 3 | Handle tools that change between staging and confirming — ACCEPT
- P2 | 4 | Specify caching per provider and on truncation — ACCEPT
- P2 | Criterion 7 | State the conditions for a cache read — ACCEPT
