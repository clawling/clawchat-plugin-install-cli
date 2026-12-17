#!/usr/bin/env python3
"""Minimal ClawChat mini app server: Python standard library only, loopback only.

Usage: python3 server.py [--port 8787]
"""
import argparse
import json
import os
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from tools.fingerprint_assets import OUT, WEB, prepare

MANIFEST_FILE = os.path.join(WEB, "clawchat-miniapp.json")
MANIFEST_PATHS = ("/.well-known/clawchat-miniapp.json", "/clawchat-miniapp.json")
IMMUTABLE = "public, max-age=31536000, immutable"
NO_STORE = "no-store, no-cache, max-age=0, must-revalidate"
TYPES = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".png": "image/png", ".svg": "image/svg+xml", ".woff2": "font/woff2"}
MAX_BODY = 16 * 1024
ASSET_NAME = re.compile(r"[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+)+")

NOTES = {"1": {"id": "1", "title": "Welcome", "body": "Tap a note to open it.", "tag": "start"}}
LOCK = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    server_version = "miniapp-example"

    def send(self, status, body, ctype, cache):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        if cache.startswith("no-store"):
            self.send_header("Pragma", "no-cache")
            self.send_header("Expires", "0")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_json(self, status, obj):
        body = json.dumps(obj).encode("utf-8")
        self.send(status, body, "application/json; charset=utf-8", NO_STORE)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        path = urlsplit(self.path).path
        if path.startswith("/api/"):
            return self.api_get(path)
        if path in MANIFEST_PATHS:
            with open(MANIFEST_FILE, "rb") as fh:
                return self.send(200, fh.read(), "application/json; charset=utf-8", NO_STORE)
        if path in ("/", "/index.html"):
            with open(os.path.join(OUT, "index.html"), "rb") as fh:
                return self.send(200, fh.read(), "text/html; charset=utf-8", NO_STORE)
        if path.startswith("/assets/"):
            name = path[len("/assets/"):]
            full = os.path.join(OUT, "assets", name)
            # Plain file names only: no separators, no "..", nothing outside assets/.
            if ASSET_NAME.fullmatch(name) and os.path.isfile(full):
                with open(full, "rb") as fh:
                    ctype = TYPES.get(os.path.splitext(name)[1], "application/octet-stream")
                    return self.send(200, fh.read(), ctype, IMMUTABLE)
        self.send(404, b"not found", "text/plain; charset=utf-8", NO_STORE)

    def api_get(self, path):
        if path == "/api/health":
            return self.send_json(200, {"ok": True})
        if path == "/api/notes":
            with LOCK:
                return self.send_json(200, {"notes": list(NOTES.values())})
        if path.startswith("/api/notes/"):
            with LOCK:
                note = NOTES.get(path[len("/api/notes/"):])
            if note:
                return self.send_json(200, note)
            return self.send_json(404, {"error": "note_not_found"})
        self.send_json(404, {"error": "not_found"})

    def do_POST(self):
        if urlsplit(self.path).path != "/api/notes":
            return self.send_json(405, {"error": "method_not_allowed"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self.send_json(400, {"error": "bad_content_length"})
        if length <= 0 or length > MAX_BODY:
            return self.send_json(413, {"error": "body_size"})
        try:
            data = json.loads(self.rfile.read(length))
            title = str(data["title"]).strip()[:80]
            body = str(data.get("body", "")).strip()[:2000]
            tag = str(data.get("tag", "")).strip()[:24]
        except (ValueError, KeyError, TypeError):
            return self.send_json(400, {"error": "invalid_json"})
        if not title:
            return self.send_json(400, {"error": "title_required"})
        with LOCK:
            note_id = str(max(int(k) for k in NOTES) + 1 if NOTES else 1)
            NOTES[note_id] = {"id": note_id, "title": title, "body": body, "tag": tag}
            note = NOTES[note_id]
        self.send_json(201, note)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8787)
    args = parser.parse_args()
    prepare()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print("serving on http://127.0.0.1:%d/" % args.port)
    server.serve_forever()


if __name__ == "__main__":
    main()
