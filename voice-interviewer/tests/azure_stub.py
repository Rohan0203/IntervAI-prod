"""A local HTTP server that answers like Azure's chat completions endpoint, from a script."""

import json
import select
import socket
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

STUB_KEY = "synthetic-key-123"


@dataclass
class Answer:
    status: int = 200
    body: object = b""
    headers: dict = field(default_factory=dict)
    delay: float = 0.0
    drip: float = 0.0  # Seconds between single bytes of the body.
    disconnect: bool = False


def completion(content="Synthetic reply.", *, finish_reason="stop", refusal=None, usage=None, **overrides):
    body = {
        "object": "chat.completion",
        "model": "synthetic-model-2026-01-01",
        "choices": [
            {
                "index": 0,
                "finish_reason": finish_reason,
                "message": {"role": "assistant", "content": content, "refusal": refusal},
            }
        ],
    }
    if usage is not None:
        body["usage"] = usage
    return Answer(body=body | overrides)


def failure(status, *, headers=None, **error):
    return Answer(status=status, body={"error": {"message": "Synthetic failure.", **error}}, headers=headers or {})


class Stub:
    def __init__(self, port):
        self.url = f"http://127.0.0.1:{port}"
        self.answers = []
        self.requests = []  # (path, lower-case headers, JSON body)
        self.hung_up = threading.Event()  # Set if the client closes its connection while it waits for an answer.

    def environ(self, **overrides):
        names = {
            "PROVIDER": "azure",
            "ENDPOINT": self.url,
            "DEPLOYMENT": "synthetic-deployment",
            "API_KEY": STUB_KEY,
            "TIMEOUT_SECONDS": "10",
        } | overrides
        return {f"VOICE_INTERVIEWER_MODEL_{name}": value for name, value in names.items()}


@contextmanager
def running_stub():
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_POST(self):
            sent = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            stub.requests.append((self.path, {k.lower(): v for k, v in self.headers.items()}, sent))
            answer = stub.answers.pop(0) if stub.answers else failure(500, code="stub_script_ran_out")
            if self.client_left(answer.delay):
                stub.hung_up.set()
                self.close_connection = True
                return
            if answer.disconnect:
                self.close_connection = True
                return
            body = answer.body if isinstance(answer.body, bytes) else json.dumps(answer.body).encode()
            try:
                self.send_response(answer.status)
                for name, value in {"Content-Type": "application/json", **answer.headers}.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if not answer.drip:
                    self.wfile.write(body)
                    return
                for byte in body:
                    self.wfile.write(bytes([byte]))
                    time.sleep(answer.drip)
            except OSError:  # The client gave up, which the timeout tests expect.
                self.close_connection = True

        def client_left(self, seconds):
            """Wait this long, or until the client closes the connection."""
            readable, _, _ = select.select([self.connection], [], [], seconds)
            try:
                return bool(readable) and self.connection.recv(1, socket.MSG_PEEK) == b""
            except OSError:
                return True

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    server.block_on_close = False
    stub = Stub(server.server_port)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    try:
        yield stub
    finally:
        server.shutdown()
        server.server_close()
