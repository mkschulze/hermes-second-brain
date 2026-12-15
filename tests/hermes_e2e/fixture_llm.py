"""A local OpenAI-compatible server for the E2E tier: no key, no model, every request recorded."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

REPLY = "FIXTURE REPLY"


class FixtureLLM:
    def __init__(self, structured=None) -> None:
        """structured: an object (or a callable taking the request body) answered, as JSON, to every request with a response_format."""
        self.requests: list[dict] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # /v1/models: Hermes asks for the context length
                self._send(
                    200,
                    "application/json",
                    json.dumps({"data": [{"id": "fixture", "context_length": 131072}]}),
                )

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append(body)
                usage = {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}
                text = REPLY
                if structured is not None and "response_format" in body:
                    obj = structured(body) if callable(structured) else structured
                    text = json.dumps(obj)
                if body.get("stream"):
                    chunk = {
                        "id": "fixture",
                        "object": "chat.completion.chunk",
                        "created": 0,
                        "model": "fixture",
                        "choices": [
                            {
                                "index": 0,
                                "delta": {"role": "assistant", "content": text},
                                "finish_reason": "stop",
                            }
                        ],
                        "usage": usage,
                    }
                    self._send(
                        200,
                        "text/event-stream",
                        "data: " + json.dumps(chunk) + "\n\ndata: [DONE]\n\n",
                    )
                    return
                reply = {
                    "id": "fixture",
                    "object": "chat.completion",
                    "created": 0,
                    "model": "fixture",
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": text},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": usage,
                }
                self._send(200, "application/json", json.dumps(reply))

            def _send(self, status: int, content_type: str, payload: str) -> None:
                data = payload.encode()
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, format, *args):
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_port}/v1"

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()
