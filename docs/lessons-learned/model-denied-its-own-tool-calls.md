# The Model Denied Its Own Tool Calls

**Date:** 2026-12-15
**Issue:** The agent looked something up, answered correctly, then told the user it had guessed
**Root Cause:** The history sent to the model left out its earlier tool calls

## The Problem

Asked for the time in Tokyo, the agent called `get_current_time` and answered correctly. On later messages it
said it had never checked, and told the user not to trust the answer. This happened in 8 of 8 conversations
with Claude Sonnet 5.5. Every automated test passed, because the stand-in model doesn't read its history critically.

## Why This Happens

Only the text of past replies was replayed. The system prompt says to look things up, so a reply that states the
time with no sign of a tool call looks to the model like something it made up.

## The Fix

```python
# WRONG - the model sees an answer that came from nowhere
history.append({"role": "assistant", "content": message.content})

# CORRECT - followed by a note from the app that lists the calls and how they ended
if message.tool_calls:
    history.append({"role": "user", "content": TOOLS_NOTE + json.dumps(calls)})
```

## The Rule Going Forward

Anything the model did must still be visible to it on later turns, even if the details are left out. After
changing what the model sees, try a conversation of several turns with a real model. The stand-in can't show this.

## Related Files

- `src/app/core/services/conversations.py`
- `tests/test_conversation_history.py`
