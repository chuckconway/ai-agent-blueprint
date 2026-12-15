#!/usr/bin/env python3
"""End-to-end smoke test: build the image, start the stack, and use it like a new user would.

Covers what unit tests cannot: the image builds and boots, migrations apply, login works,
chat streams a reply, and the worker runs a job. Uses a stub LLM, so no API key is needed.
Runs in its own compose project, so it leaves a running dev stack and its data alone.
"""

import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent
API_URL = f"http://127.0.0.1:{os.environ.get('SMOKE_API_PORT', '18000')}"
COMPOSE = [
    "docker", "compose", "-p", "blueprint-smoke",
    "-f", "docker-compose.yml", "-f", "docker-compose.smoke.yml",
]  # fmt: skip
EXPECTED_REPLY = "Hello from the stub."
FAIL_TRIGGER = "trigger-provider-failure"
TOOL_TRIGGER = "trigger-tool-call"  # the stub calls get_current_time for Asia/Tokyo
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


def request(path: str, body: dict | None = None, token: str | None = None) -> str:
    """Call the API and return the raw response body. Raises on HTTP errors."""
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    with urllib.request.urlopen(urllib.request.Request(API_URL + path, data, headers), timeout=30) as response:
        return response.read().decode()


def expect(name: str, actual: object, expected: object) -> None:
    """Print a pass line, or stop with both values."""
    if actual != expected:
        raise AssertionError(f"{name}: expected {expected!r}, got {actual!r}")
    print(f"  PASS  {name}")


def stream_chat(message: str, token: str) -> list[dict]:
    """Send a message to the streaming endpoint and return its events."""
    raw = request("/api/chat/stream", {"message": message}, token)
    return [json.loads(line.removeprefix("data: ")) for line in raw.splitlines() if line.startswith("data: ")]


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

    failed = [e["event"] for e in stream_chat(FAIL_TRIGGER, token)]
    expect("provider failure is reported as an error event", failed, ["error", "done"])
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
