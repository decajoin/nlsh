#!/usr/bin/env python3
"""A tiny stand-in for the DeepSeek API, for testing nlsh without a key.

It speaks the OpenAI-compatible /chat/completions shape and always returns a
fixed JSON command. Point nlsh at it with:

    DEEPSEEK_API_KEY=sk-test \
    DEEPSEEK_BASE_URL=http://127.0.0.1:8731 \
    nlsh --dry-run list files here

Override the canned command via env vars MOCK_COMMAND / MOCK_EXPLANATION.
"""

import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer

COMMAND = os.environ.get("MOCK_COMMAND", "ls -lah")
EXPLANATION = os.environ.get("MOCK_EXPLANATION", "列出当前目录的文件（含隐藏文件和大小）。")
PORT = int(os.environ.get("MOCK_PORT", "8731"))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # quiet
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        self.rfile.read(length)
        content = json.dumps({"command": COMMAND, "explanation": EXPLANATION})
        body = json.dumps({"choices": [{"message": {"content": content}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    print(f"mock DeepSeek on http://127.0.0.1:{PORT}  ->  {COMMAND!r}")
    HTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
