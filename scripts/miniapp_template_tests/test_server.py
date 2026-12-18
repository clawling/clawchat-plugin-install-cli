"""Unit tests for livewares/miniapp-template/example/server.py."""

from __future__ import annotations

import hashlib
import http.client
import importlib.util
import io
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import unittest

sys.dont_write_bytecode = True

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
EXAMPLE_SRC = os.path.join(REPO_ROOT, "livewares", "miniapp-template", "example")
BUILDER_PATH = os.path.join(EXAMPLE_SRC, "tools", "build_miniapp.py")
SERVER_PATH = os.path.join(EXAMPLE_SRC, "server.py")


def _load_module(name: str, file_path: str):
    spec = importlib.util.spec_from_file_location(name, file_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


builder = _load_module("miniapp_builder_for_server_test", BUILDER_PATH)
server_mod = _load_module("miniapp_server_under_test", SERVER_PATH)
# Keep test output readable: the handler's access log goes to stderr.
server_mod.MiniAppHandler.log_message = lambda self, *args: None


class MiniAppServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.mkdtemp(prefix="miniapp-server-test-")
        self.example_dir = os.path.join(self.tmp_dir, "example")
        shutil.copytree(
            EXAMPLE_SRC,
            self.example_dir,
            ignore=shutil.ignore_patterns("dist", "data", "__pycache__"),
        )
        rc = builder.run_build(
            os.path.join(self.example_dir, "miniapp"),
            os.path.join(self.example_dir, "miniapp.meta.json"),
            os.path.join(self.example_dir, "dist"),
            out_stream=io.StringIO(),
            err_stream=io.StringIO(),
        )
        self.assertEqual(rc, 0)

        with open(os.path.join(self.example_dir, "dist", "clawchat-miniapp.json"), encoding="utf-8") as fh:
            self.manifest = json.load(fh)

        self.httpd = server_mod.make_server(self.example_dir, host="127.0.0.1", port=0)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _request(
        self,
        method: str,
        path: str,
        *,
        headers: dict[str, str] | None = None,
        body: bytes | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            resp = conn.getresponse()
            data = resp.read()
            hdrs = {k.lower(): v for k, v in resp.getheaders()}
            return resp.status, hdrs, data
        finally:
            conn.close()

    def _assert_api_cache_headers(self, hdrs: dict[str, str]) -> None:
        self.assertEqual(hdrs.get("cache-control"), "no-store, private")
        self.assertEqual(hdrs.get("pragma"), "no-cache")
        self.assertEqual(hdrs.get("expires"), "0")

    def test_static_manifest_package_icon_fallback_and_head(self) -> None:
        for path in ("/.well-known/clawchat-miniapp.json?cb=1-2", "/clawchat-miniapp.json?cb=1-2"):
            status, hdrs, body = self._request("GET", path)
            self.assertEqual(status, 200)
            self.assertEqual(hdrs.get("cache-control"), "no-store, private")
            self.assertEqual(hdrs.get("content-type"), "application/json; charset=utf-8")
            self.assertEqual(json.loads(body.decode("utf-8")), self.manifest)

            h_status, h_hdrs, h_body = self._request("HEAD", path)
            self.assertEqual(h_status, 200)
            self.assertEqual(h_body, b"")
            self.assertEqual(int(h_hdrs["content-length"]), len(body))

        # Package
        sha = self.manifest["sha256"]
        status, hdrs, body = self._request("GET", f"/miniapp/pkg/{sha}")
        self.assertEqual(status, 200)
        self.assertEqual(hdrs.get("cache-control"), "private, max-age=31536000, immutable")
        self.assertEqual(hdrs.get("content-type"), "application/zip")
        self.assertEqual(hashlib.sha256(body).hexdigest(), sha)

        h_status, h_hdrs, h_body = self._request("HEAD", f"/miniapp/pkg/{sha}")
        self.assertEqual(h_status, 200)
        self.assertEqual(h_body, b"")
        self.assertEqual(int(h_hdrs["content-length"]), len(body))

        # Unknown sha & non-hex -> 404
        for missing in ("/miniapp/pkg/" + "0" * 64, "/miniapp/pkg/not-hex.zip"):
            status, hdrs, _ = self._request("GET", missing)
            self.assertEqual(status, 404)
            self.assertEqual(hdrs.get("cache-control"), "no-store")

        # Icon
        icon_url = self.manifest["icon"]
        status, hdrs, body = self._request("GET", icon_url)
        self.assertEqual(status, 200)
        self.assertEqual(hdrs.get("cache-control"), "private, max-age=31536000, immutable")
        self.assertEqual(hdrs.get("content-type"), "image/png")
        self.assertTrue(body.startswith(b"\x89PNG\r\n\x1a\n"))

        # Fallback page
        for fb in ("/", "/index.html"):
            status, hdrs, body = self._request("GET", fb)
            self.assertEqual(status, 200)
            self.assertEqual(hdrs.get("cache-control"), "no-store")
            self.assertEqual(hdrs.get("content-type"), "text/html; charset=utf-8")
            self.assertIn(b"ClawChat", body)

        # Wrong method on static path -> 405 with Allow
        status, hdrs, _ = self._request("POST", "/clawchat-miniapp.json", body=b"{}")
        self.assertEqual(status, 405)
        self.assertEqual(hdrs.get("allow"), "GET, HEAD")
        self.assertEqual(hdrs.get("cache-control"), "no-store")

    def test_api_requires_user_and_isolates_users(self) -> None:
        status, hdrs, body = self._request("GET", "/api/notes")
        self.assertEqual(status, 401)
        self.assertEqual(json.loads(body.decode("utf-8")), {"error": "no_user"})
        self._assert_api_cache_headers(hdrs)

        # User A creates a note
        payload = json.dumps({"title": "Groceries", "body": "Milk and eggs", "tags": ["home", "errands"]}).encode("utf-8")
        status, hdrs, body = self._request(
            "POST",
            "/api/notes",
            headers={"X-User-Id": "user-a", "Content-Type": "application/json"},
            body=payload,
        )
        self.assertEqual(status, 201)
        self._assert_api_cache_headers(hdrs)
        note = json.loads(body.decode("utf-8"))
        self.assertEqual(note["title"], "Groceries")
        self.assertEqual(note["tags"], ["home", "errands"])

        # User A sees it; tag filter works; /api/me and /api/tags work
        status, hdrs, body = self._request("GET", "/api/me", headers={"X-User-Id": "user-a"})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body.decode("utf-8")), {"userId": "user-a"})
        self._assert_api_cache_headers(hdrs)

        status, _, body = self._request("GET", "/api/notes?tag=home", headers={"X-User-Id": "user-a"})
        self.assertEqual(status, 200)
        self.assertEqual(len(json.loads(body.decode("utf-8"))["notes"]), 1)

        status, _, body = self._request("GET", "/api/tags", headers={"X-User-Id": "user-a"})
        self.assertEqual(status, 200)
        self.assertEqual(
            json.loads(body.decode("utf-8"))["tags"],
            [{"tag": "errands", "count": 1}, {"tag": "home", "count": 1}],
        )

        # User B cannot see user A's note
        status, _, body = self._request("GET", "/api/notes", headers={"X-User-Id": "user-b"})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body.decode("utf-8"))["notes"], [])

        status, _, _ = self._request("GET", f"/api/notes/{note['id']}", headers={"X-User-Id": "user-b"})
        self.assertEqual(status, 404)

        # User A updates and deletes the note
        upd = json.dumps({"title": "Groceries updated", "body": "Oat milk", "tags": ["home"]}).encode("utf-8")
        status, _, body = self._request(
            "PUT",
            f"/api/notes/{note['id']}",
            headers={"X-User-Id": "user-a", "Content-Type": "application/json"},
            body=upd,
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body.decode("utf-8"))["title"], "Groceries updated")

        status, hdrs, body = self._request("DELETE", f"/api/notes/{note['id']}", headers={"X-User-Id": "user-a"})
        self.assertEqual(status, 204)
        self.assertEqual(body, b"")
        self._assert_api_cache_headers(hdrs)

    def test_post_chunked_body_with_extensions_and_trailers(self) -> None:
        raw_json = json.dumps({"title": "Chunked", "body": "via tunnel", "tags": ["net"]}).encode("utf-8")
        part1 = raw_json[:15]
        part2 = raw_json[15:]
        chunked_payload = (
            f"{len(part1):x};ext=val\r\n".encode("ascii")
            + part1
            + b"\r\n"
            + f"{len(part2):x};other=\"quoted\"\r\n".encode("ascii")
            + part2
            + b"\r\n"
            + b"0;last=1\r\n"
            + b"X-Trailer: ignored\r\n"
            + b"\r\n"
        )
        request_bytes = (
            b"POST /api/notes HTTP/1.1\r\n"
            b"Host: 127.0.0.1\r\n"
            b"X-User-Id: user-chunk\r\n"
            b"Content-Type: application/json\r\n"
            b"Transfer-Encoding: chunked\r\n"
            b"Connection: close\r\n"
            b"\r\n"
            + chunked_payload
        )
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
            sock.sendall(request_bytes)
            chunks = []
            while True:
                data = sock.recv(4096)
                if not data:
                    break
                chunks.append(data)
        raw_resp = b"".join(chunks)
        head, _, body = raw_resp.partition(b"\r\n\r\n")
        status_line = head.split(b"\r\n", 1)[0].decode("ascii")
        self.assertIn(" 201 ", status_line)
        created = json.loads(body.decode("utf-8"))
        self.assertEqual(created["title"], "Chunked")
        self.assertEqual(created["tags"], ["net"])

    def test_unread_request_body_closes_the_connection(self) -> None:
        # A 401 answered before the body is read must not leave that body on a
        # kept-alive connection, where it would be parsed as the next request.
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request("POST", "/api/notes", body=b'{"title":"x"}',
                         headers={"Content-Type": "application/json"})
            resp = conn.getresponse()
            resp.read()
            self.assertEqual(resp.status, 401)
            self.assertEqual(resp.getheader("Connection"), "close")
        finally:
            conn.close()

        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request("GET", "/api/me", headers={"X-User-Id": "user-a"})
            resp = conn.getresponse()
            resp.read()
            self.assertEqual(resp.status, 200)
            self.assertIsNone(resp.getheader("Connection"))
        finally:
            conn.close()

    def test_oversize_body_returns_413(self) -> None:
        big_body = b"{" + b"a" * (server_mod.MAX_BODY_BYTES + 16) + b"}"
        status, hdrs, body = self._request(
            "POST",
            "/api/notes",
            headers={"X-User-Id": "user-big", "Content-Type": "application/json"},
            body=big_body,
        )
        self.assertEqual(status, 413)
        self._assert_api_cache_headers(hdrs)
        self.assertEqual(json.loads(body.decode("utf-8"))["error"], "body_too_large")

    def test_rebuild_is_served_live_without_restart(self) -> None:
        with open(os.path.join(self.example_dir, "miniapp", "app.css"), "a", encoding="utf-8") as fh:
            fh.write("\n/* rebuild 1.1.0 */\n")
        meta_path = os.path.join(self.example_dir, "miniapp.meta.json")
        with open(meta_path, encoding="utf-8") as fh:
            meta = json.load(fh)
        meta["version"] = "1.1.0"
        meta["changelog"] = "Live update"
        with open(meta_path, "w", encoding="utf-8") as fh:
            json.dump(meta, fh, ensure_ascii=False, indent=2)

        rc = builder.run_build(
            os.path.join(self.example_dir, "miniapp"),
            meta_path,
            os.path.join(self.example_dir, "dist"),
            out_stream=io.StringIO(),
            err_stream=io.StringIO(),
        )
        self.assertEqual(rc, 0)

        status, _, body = self._request("GET", "/.well-known/clawchat-miniapp.json")
        self.assertEqual(status, 200)
        new_manifest = json.loads(body.decode("utf-8"))
        self.assertEqual(new_manifest["version"], "1.1.0")
        self.assertNotEqual(new_manifest["sha256"], self.manifest["sha256"])

        status, _, pkg_body = self._request("GET", new_manifest["package"])
        self.assertEqual(status, 200)
        self.assertEqual(hashlib.sha256(pkg_body).hexdigest(), new_manifest["sha256"])

    def test_persistence_failure_returns_500_and_leaves_state_unchanged(self) -> None:
        orig_write = self.httpd.store._write_file

        def failing_write(_payload: bytes) -> None:
            raise OSError("disk full")

        self.httpd.store._write_file = failing_write  # type: ignore[method-assign]
        try:
            payload = json.dumps({"title": "Unsaved", "body": "must roll back", "tags": []}).encode("utf-8")
            status, hdrs, body = self._request(
                "POST",
                "/api/notes",
                headers={"X-User-Id": "user-err", "Content-Type": "application/json"},
                body=payload,
            )
            self.assertEqual(status, 500)
            self._assert_api_cache_headers(hdrs)
            self.assertEqual(json.loads(body.decode("utf-8"))["error"], "storage_failed")
        finally:
            self.httpd.store._write_file = orig_write  # type: ignore[method-assign]

        status, _, body = self._request("GET", "/api/notes", headers={"X-User-Id": "user-err"})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body.decode("utf-8"))["notes"], [])


if __name__ == "__main__":
    unittest.main()
