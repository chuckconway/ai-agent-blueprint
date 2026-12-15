"""Stand-in for the Anthropic Messages API, so the smoke test needs no API key.

Speaks the real wire format (JSON and SSE). Standard library only: it runs in a bare Python container.
"""

import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 9000
REPLY_CHUNKS = ["Hello ", "from the ", "stub."]
FAIL_TRIGGER = "trigger-provider-failure"
TOOL_TRIGGER = "trigger-tool-call"
HISTORY_TRIGGER = "trigger-history"
SLOW_TRIGGER = "trigger-slow-reply"
ACTION_TRIGGER = "trigger-irreversible-tool"
LIST_TRIGGER = "trigger-list-conversations"
DELETE_TRIGGER = "trigger-delete "  # followed by the tool's input as JSON
SLOW_SECONDS = 15
LOOKBACK_BLOCKS = 20

_cache: set[str] = set()


def use_cache(request: dict) -> dict:
    """Follow Anthropic's caching rules and return the usage, counting characters as tokens.

    Entries are written only where the request asks for it, and found only if everything
    before them is identical. Minimum sizes and expiry are left out.
    """
    blocks = [{"tools": request.get("tools", [])}, *request.get("system", [])]
    marked = [index for index, block in enumerate(blocks) if "cache_control" in block]
    blocks += [{"role": turn["role"], **block} for turn in request["messages"] for block in turn["content"]]
    if "cache_control" in request:
        marked.append(len(blocks) - 1)
    starts = [json.dumps(blocks[: index + 1]) for index in range(len(blocks))]
    visible = [start for index in marked for start in starts[max(0, index + 1 - LOOKBACK_BLOCKS) : index + 1]]
    read = max((len(start) for start in visible if start in _cache), default=0)
    written = max((len(starts[index]) for index in marked), default=0)
    _cache.update(starts[index] for index in marked)
    return {
        "input_tokens": len(starts[-1]) - max(read, written),
        "cache_read_input_tokens": read,
        "cache_creation_input_tokens": max(0, written - read),
        "output_tokens": 1,
    }


def message(content: list[dict], stop_reason: str | None, usage: dict) -> dict:
    """Build an Anthropic Message object."""
    return {
        "id": "msg_stub",
        "type": "message",
        "role": "assistant",
        "model": "stub",
        "content": content,
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": usage,
    }


def reply_to(request: dict) -> tuple[dict, str]:
    """Choose a content block and stop reason: call a tool, report its result, repeat the chat, or just reply."""
    last = request["messages"][-1]["content"]
    for block in last if isinstance(last, list) else []:
        if block["type"] == "tool_result":
            return {"type": "text", "text": f"The tool said: {block['content']}"}, "end_turn"
    if HISTORY_TRIGGER in json.dumps(last):
        texts = [block["text"] for turn in request["messages"] for block in turn["content"]]
        return {"type": "text", "text": " | ".join(texts[:-1])}, "end_turn"
    if TOOL_TRIGGER in json.dumps(last):
        call = {"name": "get_current_time", "input": {"timezone": "Asia/Tokyo"}}
        return {"type": "tool_use", "id": "call_1", **call}, "tool_use"
    text = last if isinstance(last, str) else last[-1]["text"]
    if text.startswith(DELETE_TRIGGER):
        tool_input = json.loads(text.removeprefix(DELETE_TRIGGER))
        return {"type": "tool_use", "id": "call_4", "name": "delete_conversation", "input": tool_input}, "tool_use"
    if LIST_TRIGGER in json.dumps(last):
        return {"type": "tool_use", "id": "call_3", "name": "list_conversations", "input": {}}, "tool_use"
    if ACTION_TRIGGER in json.dumps(last):
        call = {"name": "send_smoke_message", "input": {"to": "ann@example.com"}}
        return {"type": "tool_use", "id": "call_2", **call}, "tool_use"
    return {"type": "text", "text": "".join(REPLY_CHUNKS)}, "end_turn"


def stream_events(block: dict, stop_reason: str, usage: dict) -> list[dict]:
    """Build the event sequence Anthropic sends for a one-block reply."""
    if block["type"] == "tool_use":
        start = {**block, "input": {}}
        deltas = [{"type": "input_json_delta", "partial_json": json.dumps(block["input"])}]
    else:
        start = {"type": "text", "text": ""}
        chunks = REPLY_CHUNKS if block["text"] == "".join(REPLY_CHUNKS) else [block["text"]]
        deltas = [{"type": "text_delta", "text": chunk} for chunk in chunks]
    return [
        {"type": "message_start", "message": message([], None, usage)},
        {"type": "content_block_start", "index": 0, "content_block": start},
        *({"type": "content_block_delta", "index": 0, "delta": delta} for delta in deltas),
        {"type": "content_block_stop", "index": 0},
        {
            "type": "message_delta",
            "delta": {"stop_reason": stop_reason, "stop_sequence": None},
            "usage": {**usage, "output_tokens": 3},
        },
        {"type": "message_stop"},
    ]


class Handler(BaseHTTPRequestHandler):
    """Answers POST /v1/messages, and GET for the container health check."""

    def do_GET(self) -> None:
        """Report healthy."""
        self._send(200, "application/json", b"{}")

    def do_POST(self) -> None:
        """Reply with the canned message, or a 400 when the prompt asks for a failure."""
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        request = json.loads(raw)
        last = json.dumps(request["messages"][-1])
        if FAIL_TRIGGER in last:
            error = {"type": "error", "error": {"type": "invalid_request_error", "message": "stub failure"}}
            self._send(400, "application/json", json.dumps(error).encode())
            return
        block, stop_reason = reply_to(request)
        usage = use_cache(request)
        if request.get("stream"):
            events = stream_events(block, stop_reason, usage)
            chunks = [f"event: {e['type']}\ndata: {json.dumps(e)}\n\n".encode() for e in events]
            self._send(200, "text/event-stream", *chunks, pause_after=3 if SLOW_TRIGGER in last else None)
        else:
            self._send(200, "application/json", json.dumps(message([block], stop_reason, usage)).encode())

    def _send(self, status: int, content_type: str, *chunks: bytes, pause_after: int | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(sum(map(len, chunks))))
        self.end_headers()
        for number, chunk in enumerate(chunks, start=1):
            self.wfile.write(chunk)
            if number == pause_after:
                time.sleep(SLOW_SECONDS)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()  # noqa: S104 - reachable from other containers
