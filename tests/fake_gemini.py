"""A stand-in for Google's server. It speaks the same HTTP protocol, so the real SDK is tested, and it costs no Gemini calls."""
import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class FakeGemini:
    """Replies with its script in order. An item is a list of parts, or (HTTP status, error message)."""

    def __init__(self, *script):
        self.script, self.requests = list(script), []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                fake.requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                fake.path = self.path
                item = fake.script[min(len(fake.requests), len(fake.script)) - 1]
                status, answer = (item[0], {"error": {"code": item[0], "message": item[1], "status": "X"}}) if isinstance(item, tuple) else (200, reply(item))
                body = json.dumps(answer).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_):
        self.server.shutdown()
        self.server.server_close()


def reply(parts):
    usage = {"promptTokenCount": 5000, "cachedContentTokenCount": 4000, "candidatesTokenCount": 60, "thoughtsTokenCount": 40}
    return {"candidates": [{"content": {"role": "model", "parts": parts}, "finishReason": "STOP"}], "usageMetadata": usage}


def thought(text):
    return {"text": text, "thought": True}


def call(name, **args):
    return {"functionCall": {"name": name, "args": args}, "thoughtSignature": base64.b64encode(b"signed").decode()}
