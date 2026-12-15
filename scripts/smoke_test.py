#!/usr/bin/env python3
"""End-to-end smoke test: build the image, start the stack, and use it like a new user would.

Covers what unit tests cannot: the image builds and boots, migrations apply, login works,
chat streams a reply, conversations are stored, irreversible tools wait for the user,
and the worker runs a job.
Then runs the integration tests against the same database. Uses a stub LLM, so no API key is needed.
Runs in its own compose project, so it leaves a running dev stack and its data alone.
"""

import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from http.client import HTTPResponse
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent
API_URL = f"http://127.0.0.1:{os.environ.get('SMOKE_API_PORT', '18000')}"
DB_ADDRESS = f"127.0.0.1:{os.environ.get('SMOKE_DB_PORT', '15432')}"
COMPOSE = [
    "docker", "compose", "-p", "blueprint-smoke",
    "-f", "docker-compose.yml", "-f", "docker-compose.smoke.yml",
]  # fmt: skip
EXPECTED_REPLY = "Hello from the stub."
FAIL_TRIGGER = "trigger-provider-failure"
TOOL_TRIGGER = "trigger-tool-call"  # the stub calls get_current_time for Asia/Tokyo
HISTORY_TRIGGER = "trigger-history"  # the stub repeats the messages before this one
ACTION_TRIGGER = "trigger-irreversible-tool"  # the stub calls the tool in tests/smoke/irreversible_tool.py
LIST_TRIGGER = "trigger-list-conversations"  # the stub calls list_conversations
DELETE_TRIGGER = "trigger-delete "  # the stub calls delete_conversation with the JSON that follows
SLOW_TRIGGER = "trigger-slow-reply"  # the stub sends "Hello " and then stalls
STUB_API_KEY = "smoke-secret-key"  # set in docker-compose.smoke.yml

# Runs inside the API container, through the same enqueue() the application uses.
ENQUEUE_AND_WAIT = """
import asyncio
from app.core.task_queue.interface import enqueue, get_queue
from app.core.task_queue.config import DEFAULT_JOB_TIMEOUT

async def main():
    job_id = await enqueue("example_task", timeout=DEFAULT_JOB_TIMEOUT, name="smoke")
    queue = await get_queue()
    # Poll: job.refresh(until_complete=...) misses a job that finishes before it subscribes.
    for _ in range(100):
        job = await queue.job(queue.job_key_from_id(job_id))
        if job.completed:
            break
        await asyncio.sleep(0.2)
    print(job.result)

asyncio.run(main())
"""


def compose(*args: str, check: bool = True) -> str:
    """Run a compose command and return its stdout."""
    result = subprocess.run([*COMPOSE, *args], cwd=PROJECT_ROOT, stdout=subprocess.PIPE, text=True, check=check)
    return result.stdout


def open_request(path: str, body: dict | None = None, token: str | None = None) -> HTTPResponse:
    """Call the API and return the open response. Raises on HTTP errors."""
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    return urllib.request.urlopen(urllib.request.Request(API_URL + path, data, headers), timeout=30)


def request(path: str, body: dict | None = None, token: str | None = None) -> str:
    """Call the API and return the raw response body. Raises on HTTP errors."""
    with open_request(path, body, token) as response:
        return response.read().decode()


def status_of(path: str, body: dict | None, token: str) -> int:
    """Call the API and return the HTTP status."""
    try:
        with open_request(path, body, token) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        return exc.code


def expect(name: str, actual: object, expected: object) -> None:
    """Print a pass line, or stop with both values."""
    if actual != expected:
        raise AssertionError(f"{name}: expected {expected!r}, got {actual!r}")
    print(f"  PASS  {name}")


def stream_chat(message: str, token: str, conversation_id: str | None = None) -> list[dict]:
    """Send a message to the streaming endpoint and return its events."""
    raw = request("/api/chat/stream", {"message": message, "conversation_id": conversation_id}, token)
    return [json.loads(line.removeprefix("data: ")) for line in raw.splitlines() if line.startswith("data: ")]


def stored_messages(conversation_id: str, token: str) -> list[tuple[str, str, str]]:
    """Load a conversation as (role, content, status)."""
    conversation = json.loads(request(f"/api/conversations/{conversation_id}", token=token))["data"]
    return [(message["role"], message["content"], message["status"]) for message in conversation["messages"]]


def check_conversations(token: str) -> None:
    """Continue a conversation, lose the connection halfway through a reply, and continue again."""
    conversation_id = stream_chat("my first message", token)[0]["conversation_id"]
    stream_chat(HISTORY_TRIGGER, token, conversation_id)
    history = f"my first message | {EXPECTED_REPLY}"
    stored = stored_messages(conversation_id, token)
    expect("model sees the earlier messages", stored[3], ("assistant", history, "complete"))
    expect("conversation is stored", stored[:2], [
        ("user", "my first message", "complete"), ("assistant", EXPECTED_REPLY, "complete"),
    ])  # fmt: skip
    listed = json.loads(request("/api/conversations/", token=token))["data"][0]
    expect("conversation is listed", listed, {"id": conversation_id, "title": "my first message"})

    missing = {"message": "hi", "conversation_id": str(uuid.uuid4())}
    expect("unknown conversation is a 404", status_of("/api/chat/stream", missing, token), 404)

    body = {"message": SLOW_TRIGGER, "conversation_id": conversation_id}
    with open_request("/api/chat/stream", body, token) as response:
        while b"Hello" not in response.readline():
            pass
        expect("second message during a reply is a 409", status_of("/api/chat/stream", body, token), 409)
    deadline = time.monotonic() + 5  # well before the stub would finish by itself
    while stored_messages(conversation_id, token)[-1][2] == "running" and time.monotonic() < deadline:
        time.sleep(0.1)
    partial = ("assistant", "Hello ", "incomplete")
    expect("reply cut off by a disconnect is stored", stored_messages(conversation_id, token)[-1], partial)
    reply = stream_chat("still there?", token, conversation_id)
    expect("conversation continues after a disconnect", reply[-2]["content"], "stub.")


def check_confirmation(token: str) -> None:
    """Have the agent ask for an irreversible action, and check that it runs on confirmation only, once."""
    read_outbox = ("exec", "-T", "api", "sh", "-c", "cat /tmp/smoke-outbox 2>/dev/null || true")
    events = stream_chat(ACTION_TRIGGER, token)
    action = next(e for e in events if e["event"] == "action_requested")
    expect("card shows every argument", action["arguments"], {"to": "ann@example.com", "body": "Hello"})
    expect("irreversible tool waits for the user", compose(*read_outbox), "")

    path = f"/api/actions/{action['id']}/confirm"
    outcome = json.loads(request(path, {}, token))["data"]
    expect("confirmed action reports its result", (outcome["status"], outcome["result"]),
           ("done", "Sent to ann@example.com"))  # fmt: skip
    expect("second confirmation is a 409", status_of(path, {}, token), 409)
    expect("action ran once", compose(*read_outbox), "ann@example.com: Hello\n")

    conversation_id = events[0]["conversation_id"]
    reply = stream_chat(HISTORY_TRIGGER, token, conversation_id)
    expect("model sees the outcome", '"result": "Sent to ann@example.com"' in reply[1]["content"], True)


def check_caching(token: str) -> None:
    """Send two messages, and check that the second one reads the first one from the provider's cache."""
    question = "A long first question. " * 100

    def cached_tokens() -> int:
        logs = re.sub(r"\x1b\[\d*m", "", compose("logs", "--no-log-prefix", "api"))
        return int(re.findall(r"llm_usage.*cache_read_tokens=(\d+)", logs)[-1])

    conversation_id = stream_chat(question, token)[0]["conversation_id"]
    prompt_only = cached_tokens()
    expect("tools and system prompt are cached for everyone", prompt_only > 0, True)
    stream_chat("And a short one.", token, conversation_id)
    expect("earlier messages are cached", cached_tokens() > prompt_only + len(question), True)


def check_tools_know_the_user(token: str) -> None:
    """Have the agent list the user's conversations, and delete the one it is in."""
    events = stream_chat(LIST_TRIGGER, token)
    conversation = {"conversation_id": events[0]["conversation_id"], "title": LIST_TRIGGER}
    text = "".join(e["content"] for e in events if e["event"] == "text_delta")
    expect("tool sees the user's conversations", json.dumps(conversation) in text, True)

    events = stream_chat(DELETE_TRIGGER + json.dumps(conversation), token, conversation["conversation_id"])
    action = next(e for e in events if e["event"] == "action_requested")
    outcome = json.loads(request(f"/api/actions/{action['id']}/confirm", {}, token))["data"]
    expect("conversation can delete itself", (outcome["status"], outcome["result"]), ("done", "Conversation deleted"))
    path = f"/api/conversations/{conversation['conversation_id']}"
    expect("deleted conversation is gone", status_of(path, None, token), 404)


def run_integration_tests() -> None:
    """Run the tests that need a real database against the one the stack just migrated."""
    user, password, name = (os.environ.get(f"POSTGRES_{key}", "app") for key in ("USER", "PASSWORD", "DB"))
    env = {**os.environ, "DATABASE_URL": f"postgresql+asyncpg://{user}:{password}@{DB_ADDRESS}/{name}"}
    subprocess.run(["uv", "run", "pytest", "-q", "-m", "integration"], cwd=PROJECT_ROOT, env=env, check=True)


def check_stack() -> None:
    """Exercise login, chat, streaming, provider failure, and the worker."""
    login = json.loads(request("/api/auth/login", {"email": "dev@example.com", "password": "dev"}))
    token = login["access_token"]
    me = json.loads(request("/api/auth/me", token=token))
    expect("login and /me agree on the user", me, login["user"])

    reply = json.loads(request("/api/chat/", {"message": "hi"}, token))
    expect("chat replies", reply["data"]["message"], EXPECTED_REPLY)

    events = stream_chat("hi", token)
    text = "".join(e["content"] for e in events if e["event"] == "text_delta")
    expect("streamed chat replies exactly once", text, EXPECTED_REPLY)
    expect("stream ends with done", events[-1]["event"], "done")

    events = stream_chat(TOOL_TRIGGER, token)
    tool_events = [(e["event"], e["name"], e["status"]) for e in events if e["event"].startswith("tool_call")]
    started = ("tool_call_started", "get_current_time", "running")
    expect("tool call is streamed", tool_events, [started, ("tool_call_completed", "get_current_time", "done")])
    text = "".join(e["content"] for e in events if e["event"] == "text_delta")
    expect("reply uses the tool's result", re.sub(r"\d", "0", text), "The tool said: 0000-00-00 00:00:00 JST")

    check_conversations(token)
    check_confirmation(token)
    check_tools_know_the_user(token)
    check_caching(token)

    failed = [e["event"] for e in stream_chat(FAIL_TRIGGER, token)]
    expect("provider failure is reported as an error event", failed, ["conversation", "error", "done"])
    logs = compose("logs", "--no-log-prefix", "api")
    expect("provider failure is logged", "agent_stream_failed" in logs, True)
    expect("API key stays out of the logs", STUB_API_KEY in logs, False)

    result = compose("exec", "-T", "api", "python", "-c", ENQUEUE_AND_WAIT).strip()
    expect("worker runs an enqueued job", result, "Hello, smoke!")


def main() -> int:
    """Start the stack, check it, and always tear it down."""
    env_file = PROJECT_ROOT / ".env"
    if not env_file.exists():
        print("No .env file. Create one first: cp env.example .env")
        return 1
    try:
        compose("up", "--detach", "--build", "--wait", "--wait-timeout", "180", "api", "worker")
        check_stack()
        run_integration_tests()
    except (AssertionError, OSError, subprocess.CalledProcessError) as exc:
        print(f"  FAIL  {exc}")
        print(compose("logs", "--tail", "60", check=False))
        return 1
    finally:
        compose("down", "--volumes", "--remove-orphans", check=False)
    print("Smoke test passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
