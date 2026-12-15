"""Stand-in for the Anthropic Messages API, so the smoke test needs no API key.

Speaks the real wire format (JSON and SSE). Standard library only: it runs in a bare Python container.
"""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 9000
REPLY_CHUNKS = ["Hello ", "from the ", "stub."]
FAIL_TRIGGER = "trigger-provider-failure"


def message(content: list[dict], stop_reason: str | None) -> dict:
    """Build an Anthropic Message object."""
    return {
        "id": "msg_stub",
        "type": "message",
        "role": "assistant",
        "model": "stub",
        "content": content,
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 1, "output_tokens": 1},
    }


def stream_events() -> list[dict]:
    """Build the event sequence Anthropic sends for a one-block text reply."""
    deltas = [
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": chunk}}
        for chunk in REPLY_CHUNKS
    ]
    return [
        {"type": "message_start", "message": message([], None)},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        *deltas,
        {"type": "content_block_stop", "index": 0},
        {
            "type": "message_delta",
            "delta": {"stop_reason": "end_turn", "stop_sequence": None},
            "usage": {"output_tokens": 3},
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
        if FAIL_TRIGGER.encode() in raw:
            error = {"type": "error", "error": {"type": "invalid_request_error", "message": "stub failure"}}
            self._send(400, "application/json", json.dumps(error).encode())
        elif json.loads(raw).get("stream"):
            body = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in stream_events())
            self._send(200, "text/event-stream", body.encode())
        else:
            content = [{"type": "text", "text": "".join(REPLY_CHUNKS)}]
            self._send(200, "application/json", json.dumps(message(content, "end_turn")).encode())

    def _send(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()  # noqa: S104 - reachable from other containers
