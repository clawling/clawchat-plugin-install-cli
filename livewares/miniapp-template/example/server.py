#!/usr/bin/env python3
"""Minimal ClawChat mini app server (package mode v6): Python stdlib only.

Serves:
  /.well-known/clawchat-miniapp.json, /clawchat-miniapp.json  (manifest, no-store, private)
  /miniapp/pkg/<sha256>                                       (zip package, immutable)
  /miniapp/icon-<12hex>                                       (app icon, immutable)
  /, /index.html                                              (fallback page, no-store)
  /api/*                                                      (Pocket Notes demo API)

Usage:
  python3 server.py [--host 127.0.0.1] [--port 8787]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

EXAMPLE_DIR = os.path.dirname(os.path.abspath(__file__))

MANIFEST_PATHS = ("/.well-known/clawchat-miniapp.json", "/clawchat-miniapp.json")
PKG_PATH_RE = re.compile(r"^/miniapp/pkg/([0-9a-f]{64})$", re.ASCII)
ICON_PATH_RE = re.compile(r"^/miniapp/icon-([0-9a-f]{12})$", re.ASCII)
NOTE_ID_RE = re.compile(r"^[0-9A-Za-z_-]{1,64}$", re.ASCII)

CACHE_MANIFEST = "no-store, private"
CACHE_IMMUTABLE = "private, max-age=31536000, immutable"
CACHE_FALLBACK = "no-store"
CACHE_API = "no-store, private"
CACHE_ERROR = "no-store"

MAX_BODY_BYTES = 64 * 1024
MAX_CHUNK_LINE_BYTES = 4096
MAX_TITLE_LEN = 120
MAX_BODY_LEN = 4000
MAX_TAGS = 8
MAX_TAG_LEN = 24
MAX_NOTES_PER_USER = 500


class ApiError(Exception):
    def __init__(self, status: int, code: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code


def detect_image_mime(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    head = data[:512].lstrip()
    if head.startswith(b"<svg") or (head.startswith(b"<?xml") and b"<svg" in data[:2048]):
        return "image/svg+xml"
    return "application/octet-stream"


def _fsync_dir(directory: str) -> None:
    if not hasattr(os, "O_RDONLY"):
        return
    try:
        dir_fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(dir_fd)
    except OSError:
        pass
    finally:
        os.close(dir_fd)


def atomic_write_bytes(path: str, data: bytes) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(
        prefix=f".{os.path.basename(path)}.",
        suffix=".tmp",
        dir=parent,
    )
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise
    _fsync_dir(parent)


def validate_note_payload(data: Any) -> tuple[str, str, list[str]]:
    if not isinstance(data, dict):
        raise ApiError(400, "bad_json")

    title_raw = data.get("title")
    if not isinstance(title_raw, str):
        raise ApiError(400, "invalid_title")
    title = title_raw.strip()
    if not (1 <= len(title) <= MAX_TITLE_LEN):
        raise ApiError(400, "invalid_title")

    body_raw = data.get("body", "")
    if not isinstance(body_raw, str) or len(body_raw) > MAX_BODY_LEN:
        raise ApiError(400, "invalid_body")
    body = body_raw

    tags_raw = data.get("tags", [])
    if not isinstance(tags_raw, list):
        raise ApiError(400, "invalid_tags")
    tags: list[str] = []
    seen: set[str] = set()
    for item in tags_raw:
        if not isinstance(item, str):
            raise ApiError(400, "invalid_tags")
        tag = item.strip()
        if not (1 <= len(tag) <= MAX_TAG_LEN):
            raise ApiError(400, "invalid_tags")
        if tag not in seen:
            seen.add(tag)
            tags.append(tag)
    if len(tags) > MAX_TAGS:
        raise ApiError(400, "invalid_tags")

    return title, body, tags


class NotesStore:
    """Thread-safe, per-user JSON-file store with atomic write-before-reply."""

    def __init__(self, notes_path: str) -> None:
        self.path = os.path.abspath(notes_path)
        self._lock = threading.Lock()
        self._loaded = False
        self._users: dict[str, dict[str, dict[str, Any]]] = {}

    def _ensure_loaded_locked(self) -> None:
        if self._loaded:
            return
        if not os.path.exists(self.path):
            self._users = {}
            self._loaded = True
            return
        with open(self.path, "rb") as fh:
            parsed = json.loads(fh.read().decode("utf-8"))
        users = parsed.get("users") if isinstance(parsed, dict) else None
        if not isinstance(users, dict) or not all(
            isinstance(notes, dict) and all(isinstance(n, dict) for n in notes.values())
            for notes in users.values()
        ):
            raise ValueError("corrupt notes store")
        self._users = parsed["users"]
        self._loaded = True

    def _write_file(self, payload: bytes) -> None:
        atomic_write_bytes(self.path, payload)

    def _persist_locked(self, next_users: dict[str, dict[str, dict[str, Any]]]) -> None:
        payload = (json.dumps({"users": next_users}, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        self._write_file(payload)

    def list_notes(self, user_id: str, tag: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            self._ensure_loaded_locked()
            notes = list(self._users.get(user_id, {}).values())
            if tag:
                notes = [n for n in notes if tag in n.get("tags", [])]
            notes.sort(key=lambda n: (-int(n.get("updatedAt", 0)), -int(n.get("createdAt", 0)), str(n.get("id", ""))))
            return [dict(n, tags=list(n.get("tags", []))) for n in notes]

    def get_note(self, user_id: str, note_id: str) -> dict[str, Any] | None:
        with self._lock:
            self._ensure_loaded_locked()
            note = self._users.get(user_id, {}).get(note_id)
            if note is None:
                return None
            return dict(note, tags=list(note.get("tags", [])))

    def create_note(self, user_id: str, title: str, body: str, tags: list[str]) -> dict[str, Any]:
        with self._lock:
            self._ensure_loaded_locked()
            cur_user_notes = self._users.get(user_id, {})
            if len(cur_user_notes) >= MAX_NOTES_PER_USER:
                raise ApiError(409, "too_many_notes")
            now_ms = int(time.time() * 1000)
            note_id = secrets.token_hex(8)
            while note_id in cur_user_notes:
                note_id = secrets.token_hex(8)
            note = {
                "id": note_id,
                "title": title,
                "body": body,
                "tags": list(tags),
                "createdAt": now_ms,
                "updatedAt": now_ms,
            }
            next_user_notes = dict(cur_user_notes)
            next_user_notes[note_id] = note
            next_users = dict(self._users)
            next_users[user_id] = next_user_notes
            self._persist_locked(next_users)
            self._users = next_users
            return dict(note, tags=list(note["tags"]))

    def update_note(self, user_id: str, note_id: str, title: str, body: str, tags: list[str]) -> dict[str, Any] | None:
        with self._lock:
            self._ensure_loaded_locked()
            cur_user_notes = self._users.get(user_id, {})
            existing = cur_user_notes.get(note_id)
            if existing is None:
                return None
            now_ms = int(time.time() * 1000)
            updated = {
                "id": note_id,
                "title": title,
                "body": body,
                "tags": list(tags),
                "createdAt": existing["createdAt"],
                "updatedAt": max(now_ms, int(existing.get("updatedAt", 0))),
            }
            next_user_notes = dict(cur_user_notes)
            next_user_notes[note_id] = updated
            next_users = dict(self._users)
            next_users[user_id] = next_user_notes
            self._persist_locked(next_users)
            self._users = next_users
            return dict(updated, tags=list(updated["tags"]))

    def delete_note(self, user_id: str, note_id: str) -> bool:
        with self._lock:
            self._ensure_loaded_locked()
            cur_user_notes = self._users.get(user_id, {})
            if note_id not in cur_user_notes:
                return False
            next_user_notes = dict(cur_user_notes)
            del next_user_notes[note_id]
            next_users = dict(self._users)
            next_users[user_id] = next_user_notes
            self._persist_locked(next_users)
            self._users = next_users
            return True

    def list_tags(self, user_id: str) -> list[dict[str, Any]]:
        with self._lock:
            self._ensure_loaded_locked()
            counts: dict[str, int] = {}
            for note in self._users.get(user_id, {}).values():
                for tag in note.get("tags", []):
                    counts[tag] = counts.get(tag, 0) + 1
            return [
                {"tag": tag, "count": count}
                for tag, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
            ]


class MiniAppServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        example_dir: str,
        data_dir: str | None = None,
    ) -> None:
        self.example_dir = os.path.abspath(example_dir)
        self.dist_dir = os.path.join(self.example_dir, "dist")
        self.fallback_file = os.path.join(self.example_dir, "web", "fallback.html")
        self.data_dir = os.path.abspath(data_dir) if data_dir is not None else os.path.join(self.example_dir, "data")
        self.store = NotesStore(os.path.join(self.data_dir, "notes.json"))
        super().__init__(server_address, MiniAppHandler)


class MiniAppHandler(BaseHTTPRequestHandler):
    server_version = "clawchat-miniapp-example/2.0"
    protocol_version = "HTTP/1.1"
    _body_read = False
    server: MiniAppServer  # type: ignore[assignment]

    def log_request(self, code: Any = "-", size: Any = "-") -> None:
        # Method, path without the query string, and status only: never request
        # bodies, query values or identity headers such as X-User-Id.
        path = urlsplit(self.path).path
        self.log_message("%s %s %s", self.command, path, str(code))

    def _has_unread_body(self) -> bool:
        if self._body_read:
            return False
        te = self.headers.get("Transfer-Encoding", "")
        if te.strip():
            return True
        cl = (self.headers.get("Content-Length") or "").strip()
        return cl not in ("", "0")

    def _send_bytes(
        self,
        status: int,
        body: bytes,
        content_type: str | None,
        cache_control: str,
        *,
        is_api: bool = False,
        allow: str | None = None,
    ) -> None:
        if self._has_unread_body():
            # A body we did not read would be parsed as the next request on a
            # kept-alive connection: close it instead.
            self.close_connection = True
        self.send_response(status)
        if self.close_connection:
            self.send_header("Connection", "close")
        if content_type is not None:
            self.send_header("Content-Type", content_type)
        if status != 204:
            self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache_control)
        if is_api:
            self.send_header("Pragma", "no-cache")
            self.send_header("Expires", "0")
        if allow is not None:
            self.send_header("Allow", allow)
        self.end_headers()
        if self.command != "HEAD" and status != 204 and body:
            self.wfile.write(body)

    def _send_api_json(self, status: int, obj: Any, *, allow: str | None = None) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._send_bytes(
            status,
            body,
            "application/json; charset=utf-8",
            CACHE_API,
            is_api=True,
            allow=allow,
        )

    def _send_api_204(self) -> None:
        self._send_bytes(204, b"", None, CACHE_API, is_api=True)

    def _send_error_text(self, status: int, text: str, *, allow: str | None = None) -> None:
        self._send_bytes(status, text.encode("utf-8"), "text/plain; charset=utf-8", CACHE_ERROR, allow=allow)

    def _read_exact(self, length: int) -> bytes:
        chunks: list[bytes] = []
        remaining = length
        while remaining > 0:
            part = self.rfile.read(remaining)
            if not part:
                raise ApiError(400, "unexpected_eof")
            chunks.append(part)
            remaining -= len(part)
        return b"".join(chunks)

    def _read_chunked_body(self) -> bytes:
        out = bytearray()
        while True:
            line = self.rfile.readline(MAX_CHUNK_LINE_BYTES + 1)
            if not line or len(line) > MAX_CHUNK_LINE_BYTES:
                self.close_connection = True
                raise ApiError(400, "bad_chunk")
            if not line.endswith(b"\n"):
                self.close_connection = True
                raise ApiError(400, "bad_chunk")
            size_token = line.rstrip(b"\r\n").split(b";", 1)[0].strip()
            if not size_token:
                self.close_connection = True
                raise ApiError(400, "bad_chunk")
            try:
                chunk_size = int(size_token, 16)
            except ValueError:
                self.close_connection = True
                raise ApiError(400, "bad_chunk")
            if chunk_size < 0:
                self.close_connection = True
                raise ApiError(400, "bad_chunk")
            if chunk_size == 0:
                # Discard optional trailer headers until the terminating empty line.
                while True:
                    trailer = self.rfile.readline(MAX_CHUNK_LINE_BYTES + 1)
                    if not trailer or trailer in (b"\r\n", b"\n"):
                        break
                    if len(trailer) > MAX_CHUNK_LINE_BYTES:
                        self.close_connection = True
                        raise ApiError(400, "bad_chunk")
                return bytes(out)
            if len(out) + chunk_size > MAX_BODY_BYTES:
                self.close_connection = True
                raise ApiError(413, "body_too_large")
            out.extend(self._read_exact(chunk_size))
            crlf = self.rfile.readline(4)
            if crlf not in (b"\r\n", b"\n"):
                self.close_connection = True
                raise ApiError(400, "bad_chunk")

    def _read_json_object(self) -> dict[str, Any]:
        self._body_read = True
        te = self.headers.get("Transfer-Encoding", "")
        encodings = [part.strip().lower() for part in te.split(",") if part.strip()]
        if "chunked" in encodings:
            raw = self._read_chunked_body()
        else:
            cl_header = self.headers.get("Content-Length")
            if cl_header is None:
                raw = b""
            else:
                try:
                    length = int(cl_header.strip())
                except ValueError:
                    self.close_connection = True
                    raise ApiError(400, "bad_content_length")
                if length < 0:
                    self.close_connection = True
                    raise ApiError(400, "bad_content_length")
                if length > MAX_BODY_BYTES:
                    self.close_connection = True
                    raise ApiError(413, "body_too_large")
                raw = self._read_exact(length)
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ApiError(400, "bad_json")
        if not isinstance(parsed, dict):
            raise ApiError(400, "bad_json")
        return parsed

    def _serve_file(self, full_path: str, content_type: str | None, cache_control: str) -> None:
        if not os.path.isfile(full_path):
            self._send_error_text(404, "not found")
            return
        try:
            with open(full_path, "rb") as fh:
                data = fh.read()
        except OSError:
            self._send_error_text(500, "read error")
            return
        ctype = content_type if content_type is not None else detect_image_mime(data)
        self._send_bytes(200, data, ctype, cache_control)

    def _dispatch(self) -> None:
        self._body_read = False
        parts = urlsplit(self.path)
        path = parts.path

        if path.startswith("/api/"):
            self._handle_api(path, parts.query)
            return

        if path in MANIFEST_PATHS:
            if self.command not in ("GET", "HEAD"):
                self._send_error_text(405, "method not allowed", allow="GET, HEAD")
                return
            self._serve_file(
                os.path.join(self.server.dist_dir, "clawchat-miniapp.json"),
                "application/json; charset=utf-8",
                CACHE_MANIFEST,
            )
            return

        pkg_match = PKG_PATH_RE.fullmatch(path)
        if pkg_match:
            if self.command not in ("GET", "HEAD"):
                self._send_error_text(405, "method not allowed", allow="GET, HEAD")
                return
            self._serve_file(
                os.path.join(self.server.dist_dir, "pkg", pkg_match.group(1)),
                "application/zip",
                CACHE_IMMUTABLE,
            )
            return

        icon_match = ICON_PATH_RE.fullmatch(path)
        if icon_match:
            if self.command not in ("GET", "HEAD"):
                self._send_error_text(405, "method not allowed", allow="GET, HEAD")
                return
            self._serve_file(
                os.path.join(self.server.dist_dir, "icon", icon_match.group(1)),
                None,
                CACHE_IMMUTABLE,
            )
            return

        if path in ("/", "/index.html"):
            if self.command not in ("GET", "HEAD"):
                self._send_error_text(405, "method not allowed", allow="GET, HEAD")
                return
            self._serve_file(
                self.server.fallback_file,
                "text/html; charset=utf-8",
                CACHE_FALLBACK,
            )
            return

        self._send_error_text(404, "not found")

    def _handle_api(self, path: str, query: str) -> None:
        user_id = (self.headers.get("X-User-Id") or "").strip()
        if not user_id:
            self._send_api_json(401, {"error": "no_user"})
            return

        try:
            if path == "/api/me":
                if self.command != "GET":
                    self._send_api_json(405, {"error": "method_not_allowed"}, allow="GET")
                    return
                self._send_api_json(200, {"userId": user_id})
                return

            if path == "/api/tags":
                if self.command != "GET":
                    self._send_api_json(405, {"error": "method_not_allowed"}, allow="GET")
                    return
                self._send_api_json(200, {"tags": self.server.store.list_tags(user_id)})
                return

            if path == "/api/notes":
                if self.command == "GET":
                    params = parse_qs(query, keep_blank_values=False)
                    tag = params.get("tag", [None])[0]
                    self._send_api_json(200, {"notes": self.server.store.list_notes(user_id, tag=tag)})
                    return
                if self.command == "POST":
                    payload = self._read_json_object()
                    title, body, tags = validate_note_payload(payload)
                    note = self.server.store.create_note(user_id, title, body, tags)
                    self._send_api_json(201, note)
                    return
                self._send_api_json(405, {"error": "method_not_allowed"}, allow="GET, POST")
                return

            if path.startswith("/api/notes/"):
                note_id = path[len("/api/notes/"):]
                if not NOTE_ID_RE.fullmatch(note_id):
                    self._send_api_json(404, {"error": "not_found"})
                    return
                if self.command == "GET":
                    note = self.server.store.get_note(user_id, note_id)
                    if note is None:
                        self._send_api_json(404, {"error": "not_found"})
                        return
                    self._send_api_json(200, note)
                    return
                if self.command == "PUT":
                    payload = self._read_json_object()
                    title, body, tags = validate_note_payload(payload)
                    note = self.server.store.update_note(user_id, note_id, title, body, tags)
                    if note is None:
                        self._send_api_json(404, {"error": "not_found"})
                        return
                    self._send_api_json(200, note)
                    return
                if self.command == "DELETE":
                    deleted = self.server.store.delete_note(user_id, note_id)
                    if not deleted:
                        self._send_api_json(404, {"error": "not_found"})
                        return
                    self._send_api_204()
                    return
                self._send_api_json(405, {"error": "method_not_allowed"}, allow="GET, PUT, DELETE")
                return

            self._send_api_json(404, {"error": "not_found"})
        except ApiError as exc:
            self._send_api_json(exc.status, {"error": exc.code})
        except (OSError, ValueError):
            self._send_api_json(500, {"error": "storage_failed"})

    def do_GET(self) -> None:
        self._dispatch()

    def do_HEAD(self) -> None:
        self._dispatch()

    def do_POST(self) -> None:
        self._dispatch()

    def do_PUT(self) -> None:
        self._dispatch()

    def do_DELETE(self) -> None:
        self._dispatch()

    def do_PATCH(self) -> None:
        self._dispatch()

    def do_OPTIONS(self) -> None:
        self._dispatch()


def make_server(
    example_dir: str = EXAMPLE_DIR,
    host: str = "127.0.0.1",
    port: int = 8787,
    data_dir: str | None = None,
) -> MiniAppServer:
    return MiniAppServer((host, port), example_dir=example_dir, data_dir=data_dir)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Serve a built ClawChat mini app package and demo API.")
    parser.add_argument("--host", default="127.0.0.1", help="bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8787, help="listen port (default: 8787)")
    parser.add_argument("--data-dir", default=None, help="directory for notes.json (default: <example>/data)")
    args = parser.parse_args(argv)
    server = make_server(EXAMPLE_DIR, host=args.host, port=args.port, data_dir=args.data_dir)
    actual_host, actual_port = server.server_address[:2]
    print(f"serving on http://{actual_host}:{actual_port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
